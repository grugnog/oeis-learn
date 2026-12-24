# Transfer eligibility and correctness

## Historical membership audit

Run from this specification directory with the [pinned export and frozen
split](results.md) in private storage.

```bash
python study/related_audit.py "$EXPORT" "$PRIVATE/panels.json"
```

The audit verifies the panel digest, publication manifest and membership
receipt. It reconstructs the first generation of each entry and checks the
two frozen query lists exactly. Later membership records contribute exclusion
keys only. A repeated structure means identical published program text,
regardless of fitted constants. Component labels connect sampled
original, proposed and selected programs. They are incomplete and can group
mathematically unrelated entries.

| Aggregate | Generation 1 | Generation 18 |
| --- | ---: | ---: |
| Entries already seen | 5,851 | 6,312 |
| Earlier memberships | 466,456 | 516,964 |
| Earlier entries without a component label | 850 | 1,041 |
| Later queries excluding inspected examples | 788 | 335 |
| Repeated structures | 149 | 47 |
| Earlier rows matching a held-back structure | 1,936 | 1,058 |
| Queries with an earlier exact structure | 57 | 24 |
| Queries with an earlier labeled component | 3 | 2 |
| Queries with an inspected labeled component | 0 | 0 |
| Queries flagged by any of the three checks | 58 | 25 |
| Queries missing a component label | 431 | 240 |
| Labeled queries without observed overlap | 337 | 90 |

All 335 later queries recur in the first cut. Flags can overlap, and some
queries with an exact match have no component label. Neither the presence of
a historical membership nor its absence proves which tokens the learner
sampled. The earlier compact weights have publication receipts. Full
optimizer snapshots, complete alias history, and pre-exposure training
receipts are unavailable. The remaining 337 and 90 queries are **not
certified independent**. No historical recall, discovery effect or
out-of-time generalization follows from these counts. This audit reads no
prompts, fitted answers, verification terms or reserved outcomes.

## Controlled CPU exercise

```bash
python study/relatives.py check > "$PRIVATE/relatives-check.json"
```

A generator fixes five mathematical families before ranking. The first cut
has five queries and seven available donors, the second has four of those
queries and eight donors. Each cut includes a cube with no eligible relative.
Two queries in the first cut agree on all 20 visible terms and diverge
thereafter. A pre-cut structural clone and a future solution are excluded.
A single fresh CPU training step with seed 83 records every exposed target.
Each method starts from the same cut-specific weights and a fresh fit cache.
Seed 8 supplies two fit opportunities per query. All 234 opportunities across
13 methods and two dependent cuts were checked against an exhaustive guest
oracle over 40 original terms per entry.

The entries in the table are paired counts for cuts 1 and 2. Recall columns
count queries with a relative by the indicated depth, out of four and
three eligible queries respectively. Live search returns at most three
entries. The other-entry column counts previously unsolved recipients
different from a proposal's origin. A recipient can be found both ways,
so the final column deduplicates the union.

| Method | At 1 | At 3 | At 5 | At 20 | Fitted | Direct | Other | Distinct gains |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| current | 2/1 | 4/2 | 4/3 | 4/3 | 7/7 | 1/1 | 1/1 | 2/2 |
| random | 1/0 | 3/1 | 4/2 | 4/3 | 4/6 | 1/1 | 2/1 | 3/2 |
| shape | 2/1 | 3/1 | 4/2 | 4/3 | 8/8 | 2/1 | 2/1 | 3/2 |
| body | 1/0 | 2/0 | 3/1 | 4/3 | 7/8 | 1/0 | 2/1 | 2/1 |
| updates | 1/0 | 2/0 | 3/1 | 4/3 | 7/8 | 1/0 | 2/1 | 2/1 |
| idf | 2/1 | 3/2 | 4/3 | 4/3 | 5/4 | 1/1 | 1/1 | 2/2 |
| structure | 2/1 | 3/2 | 4/3 | 4/3 | 5/4 | 1/1 | 1/1 | 2/2 |
| encoder | 1/0 | 2/2 | 3/2 | 4/3 | 5/6 | 1/0 | 1/1 | 2/1 |
| writer | 1/1 | 3/1 | 4/2 | 4/3 | 7/5 | 1/0 | 1/0 | 1/0 |
| combined | 0/1 | 3/2 | 4/3 | 4/3 | 5/4 | 0/0 | 0/0 | 0/0 |
| live | 0/1 | 3/2 | 3/2 | 3/2 | 5/4 | 0/0 | 1/1 | 1/1 |
| combined+adapt | 0/1 | 3/2 | 4/3 | 4/3 | 5/4 | 0/0 | 0/0 | 0/0 |
| live+adapt | 0/1 | 3/2 | 3/2 | 3/2 | 3/2 | 0/0 | 0/0 | 0/0 |

At depth three the live shortlist lost the shifted-square relative in
both cuts and gained the constant relative in both. The current donor
method rediscovered the constant target and found one additional identity
entry in each cut. Live search found only the identity entry. The combined
ranking yielded no new recipient. Replacing repeated literal ones by a
shared parameter did not improve either ranking's outcome. These single-seed
correctness checks give no basis for a claim about timing, model quality or
a change to default proposal costs. Keep repeated-seed timing and any
deployment decision separate.
