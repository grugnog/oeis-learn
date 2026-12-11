"""Disposable, CPU-only proposal probe. Run inside an installed oeis-learn image."""
import argparse
from collections import Counter
from functools import lru_cache
import json
from math import ceil
import random
import re
from statistics import median

from oeis_learn import _native

BINDINGS = {"zero": ("0",), "one": ("1",), "two": ("2",), "negative": ("-3",),
            "mixed": ("2", "-3", "5", "7", "-11")}
INDICES = ["-3", "-1", "0", "1", "2", "3", "5", "8", "13", "21"]
# Synthetic parents, weighted equally. They are independent of any training checkpoint.
PARENTS = [
    "(program (return (int 1)))",
    "(program (return $index))",
    "(program (return (add $index (param.get p0))))",
    "(program (return (mul $index $index)))",
    "(program (return (select (lt $index (int 0)) (param.get p0) $index)))",
    "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (add (get $b0) $index))) (return (get $b0)))",
]

@lru_cache(maxsize=8192)
def size(source):
    return len(json.loads(_native.tokens(source)))

@lru_cache(maxsize=8192)
def simplify(source, binding=None):
    result = json.loads(_native.normalize(source, None, binding))
    return result["structure"], tuple(result["assignment"] or ())

@lru_cache(maxsize=8192)
def outputs(ground):
    return tuple((r["outcome"], r.get("value")) for r in json.loads(_native.execute(ground, INDICES)))

def signature(source, assignment):
    return outputs(_native.validate_assignment(source, assignment))

def assignments(source, values):
    count = len(set(re.findall(r"param\.get p([0-9]+)", source)))
    return tuple(values[i % len(values)] for i in range(count))

def numeric_difference(a, b):
    return any(ak == bk == "value" and av != bv for (ak, av), (bk, bv) in zip(a, b))

def sample_arm(label, pairs, behavioral):
    totals = Counter()
    lengths = [[], []]
    distinct = [set(), set()]
    all_sigs = set()
    binding_results = {name: Counter() for name in BINDINGS}
    for i, (parent, child) in enumerate(pairs):
        totals["attempts"] += 1
        if child is None:
            totals["no_proposal"] += 1
            continue
        normalized = simplify(child)[0]
        before, after = size(child), size(normalized)
        totals["proposals"] += 1
        totals["changed_structure"] += normalized != child
        totals["smaller"] += after < before
        totals["raw_leaf"] += before == 4
        totals["normalized_leaf"] += after == 4
        totals["newly_leaf"] += before > 4 and after == 4
        for position, (structure, n) in enumerate(((child, before), (normalized, after))):
            lengths[position].append(n)
            distinct[position].add(structure)
        if parent is not None:
            same = simplify(parent)[0] == normalized
            totals["same_parent_raw"] += parent == child
            totals["same_parent_normalized"] += same
            totals["different_raw_but_same_normalized_parent"] += same and parent != child
        if i >= behavioral:
            continue
        totals["behavior_probed"] += 1
        child_sigs, parent_sigs, uniform_children, rewritten_sigs = [], [], [], []
        for name, values in BINDINGS.items():
            bucket = binding_results[name]
            binding = assignments(child, values)
            raw_sig = signature(child, binding)
            rewritten, mapped = simplify(child, binding)
            post_sig = signature(rewritten, mapped)
            child_sigs.append(raw_sig)
            rewritten_sigs.append(post_sig)
            bucket["probed"] += 1
            bucket["changed_structure"] += rewritten != child
            bucket["shrunk"] += size(rewritten) < before
            bucket["bound_leaf"] += size(rewritten) == 4
            bucket["newly_leaf_from_raw"] += size(rewritten) == 4 and before > 4
            bucket["extra_leaf_beyond_unbound"] += size(rewritten) == 4 and after > 4
            bucket["raw_vs_bound_rewrite_different_probe"] += post_sig != raw_sig
            bucket["raw_vs_bound_rewrite_different_numeric_value"] += numeric_difference(raw_sig, post_sig)
            numeric = all(outcome == "value" for outcome, _ in raw_sig)
            bucket["all_probes_numeric"] += numeric
            bucket["index_constant"] += numeric and len(set(raw_sig)) == 1
            bucket["no_numeric_output"] += all(outcome != "value" for outcome, _ in raw_sig)
            # Parent-child alignment is unambiguous for uniform slot bindings.
            # A mutation can renumber slots. Mixed-position probes are used for
            # child diversity and original vs mapped rewrite equivalence only.
            if parent and name != "mixed":
                ps = signature(parent, assignments(parent, values))
                parent_sigs.append(ps)
                uniform_children.append(raw_sig)
                differs = numeric_difference(ps, raw_sig)
                bucket["same_parent_probe"] += ps == raw_sig
                bucket["changed_parent_numeric_value"] += differs
                bucket["only_outcome_difference"] += raw_sig != ps and not differs
        all_sigs.add(tuple(child_sigs))
        totals["raw_vs_bound_rewrite_different_probe"] += rewritten_sigs != child_sigs
        totals["raw_vs_bound_rewrite_different_numeric_value"] += any(
            numeric_difference(a,b) for a,b in zip(child_sigs, rewritten_sigs))
        all_values = all(outcome == "value" for sig in child_sigs for outcome, _ in sig)
        totals["all_probes_numeric"] += all_values
        totals["index_constant_each_binding"] += all_values and all(len(set(sig)) == 1 for sig in child_sigs)
        totals["no_numeric_output"] += all(o != "value" for sig in child_sigs for o, _ in sig)
        if parent:
            same = parent_sigs == uniform_children
            totals["same_parent_probe"] += same
            totals["same_parent_probe_no_numeric_evidence"] += same and all(
                o != "value" for sig in uniform_children for o, _ in sig)
            changed_value = any(numeric_difference(ps,cs) for ps,cs in zip(parent_sigs, uniform_children))
            totals["changed_parent_numeric_value"] += changed_value
            totals["only_outcome_difference"] += not changed_value and not same
    result = dict(arm=label, counts=dict(totals), unique_raw=len(distinct[0]),
                  unique_normalized=len(distinct[1]), unique_probe_signatures=len(all_sigs),
                  by_binding={name: dict(counts) for name, counts in binding_results.items()})
    for name, ns in zip(["raw_tokens", "normalized_tokens"], lengths):
        if ns:
            result[name] = dict(mean=round(sum(ns)/len(ns), 2), median=median(ns),
                                p90=sorted(ns)[ceil(.9*len(ns))-1])
    print(json.dumps(result, sort_keys=True), flush=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--draws", type=int, default=1536)
    parser.add_argument("--probe", type=int, default=192)
    parser.add_argument("--seed", type=int, default=20261211)
    args = parser.parse_args()
    if args.draws < 1 or not 0 <= args.probe <= args.draws:
        parser.error("--draws must be positive and --probe between zero and --draws")
    print(json.dumps(dict(seed=args.seed, revision=_native.build_revision(),
                          indices=INDICES, bindings=BINDINGS, parents=PARENTS)), flush=True)
    rng = random.Random(args.seed)
    budgets_and_seeds = [(rng.expovariate(1 / 16), rng.getrandbits(64)) for _ in range(args.draws)]
    for label, scale in [("fresh_current", 1), ("fresh_double_exp_mean", 2)]:
        jobs = [(min(128, 4+int(scale*e)), s) for e,s in budgets_and_seeds]
        sample_arm(label, ((None,x) for x in _native.draws(jobs)), args.probe)
    for label, kind in [("expression_mutation", "ordinary"), ("accumulator_mutation", "stateful"),
                        ("refined_accumulator_mutation", "refined")]:
        jobs = [(PARENTS[-1] if kind == "refined" else PARENTS[i % len(PARENTS)], 20, s, False)
                for i, (_,s) in enumerate(budgets_and_seeds)]
        rows = list(range(len(jobs)))
        changes = (_native.edits(jobs) if kind == "ordinary" else
                   _native.edits(jobs, rows, rows if kind == "refined" else []))
        sample_arm(label, ((j[0], c[0] if c else None) for j,c in zip(jobs, changes)), args.probe)
    # The refit API deliberately returns the same template plus a different training subset.
    parents = [p for p in PARENTS if "param.get" in p]
    jobs = [(parents[i % len(parents)], 20, s, True) for i,(_,s) in enumerate(budgets_and_seeds)]
    changes = _native.edits(jobs)
    print(json.dumps(dict(arm="constant_refit", attempts=len(jobs),
                          unchanged_template=sum(c is not None and c[0] == j[0] for c,j in zip(changes,jobs)),
                          different_subset=sum(c is not None and list(c[1]) != list(range(20)) for c in changes))),
          flush=True)

if __name__ == "__main__":
    main()
