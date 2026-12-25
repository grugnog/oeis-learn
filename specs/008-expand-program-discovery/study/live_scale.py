"""CPU diagnostic for live candidate cost and recall against full scoring."""

import json
from statistics import median
from time import process_time_ns

import torch

from oeis_learn.learning import Learner
from oeis_learn.related import Donor, RelatedSearch


def fixture(n):
    shapes = ("(param.get p0)", "(add $index (param.get p0))", "(mul $index (param.get p0))",
              "(add (mul $index $index) (param.get p0))")
    donors, prompts = [], {}
    for i in range(1, n + 1):
        entry, kind = f"A{i:06}", i % len(shapes)
        program = f"(program (return {shapes[kind]}))"
        donors.append(Donor(entry, program, f"b{i:06}", (str(i),)))
        terms = [(str(x), str((i, x + i, x * i, x*x + i)[kind])) for x in range(20)]
        prompts[entry] = dict(entry=entry, revision="fixture", terms=terms)
    return donors, prompts


def encoded(args):
    # Estimate input data volume on a common encoding. PyO3 accepts objects directly.
    return len(json.dumps(args, separators=(",", ":")).encode())


def measure(learner, n):
    donors, prompts = fixture(n)
    start = process_time_ns()
    search = RelatedSearch(1, "membership/1", donors, prompts, learner)
    search.index.prepare([(e, search.prompts[e]["terms"]) for e in search.by_entry])
    search.prepared = True
    initial = (process_time_ns() - start) / 1e6

    refresh, live, exhaustive, before, after, recall, lengths = [], [], [], [], [], [], []
    for step in range(2, 12):
        donor = donors[step]
        start = process_time_ns()
        search.refresh(step, f"membership/{step}", [donor.entry], [donor], {donor.entry: prompts[donor.entry]})
        refresh.append((process_time_ns() - start) / 1e6)
    # Use two targets from each family at the far end of common posting lists.
    for target in donors[-8:]:
        prompt = prompts[target.entry]
        proposals = [target.structure]
        args = [target.entry, prompt["terms"], [target.structure], proposals, 20]
        visible = [(e, p["terms"]) for e, p in prompts.items() if e != target.entry]
        before.append(encoded([*args[:2], visible, *args[2:]]))
        after.append(encoded(args))
        start = process_time_ns()
        rows = search.live(prompt, proposals, limit=20)
        live.append((process_time_ns() - start) / 1e6)
        lengths.append(rows["scope"]["shortlist"])
        start = process_time_ns()
        full = search.query(entry=target.entry, limit=20)
        exhaustive.append((process_time_ns() - start) / 1e6)
        got = [r["entry"] for r in rows["results"]]
        expected = [r["entry"] for r in full["results"]]
        assert len(expected) == 20 and lengths[-1] <= 60
        recall.append([len(set(got[:k]) & set(expected[:k])) for k in (1, 5, 20)])
    return dict(entries=n, initial_ms=initial, old_max_bytes=max(before), new_max_bytes=max(after),
                delta_median_ms=median(refresh), live_median_ms=median(live), full_median_ms=median(exhaustive),
                shortlist_max=max(lengths), exhaustive_overlaps=[sum(c) for c in zip(*recall)])


if __name__ == "__main__":
    torch.set_num_threads(1)
    torch.manual_seed(83)
    model = Learner("cpu")
    for size in (64, 512, 4096):
        print(json.dumps(measure(model, size)), flush=True)
