# Transfer eligibility and correctness

These are archived experiments. Reproduce each run at its recorded revision.
The [driver inventory](retirement.md) identifies the final research checkout.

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

## Controlled transfer study

**Keep the current donor policy as the default.** In both cuts it verified
two new entries per seed. Live ranking verified one, entirely through an
other-entry match. Exhaustive combined ranking verified none. Visible
shape alone merits a larger comparison. Its one extra entry in the first
cut comes from a single family absent as a query in the second.

From this specification directory, use separate private paths for the
single-seed oracle exercise and the paired study.

```bash
python study/relatives.py check > "$PRIVATE/relatives-check.json"
python study/relatives.py time "$PRIVATE/relatives-run" > "$PRIVATE/rel-time.log" 2>&1
```

Study SHA-256
`e3a9f63772c4f5611005a39b9382d4be796b7f9b5047b7ced9ac86e7e97a4789`.
The manifest, per-attempt digests, ordered arms, final log and summary
agree. The host exposed a three-CPU capacity. OpenMP, MKL, OpenBLAS and
Rayon each had a one-thread limit. The seed-8 exercise covered 234 opportunities. The paired study
covered 936 across 13 methods, two cuts and seeds 8, 19, 31 and 53.
All eight scheduled units completed. Seven retries reproduced the
original rankings, fit outcomes and recipients. Every recipient vector
matched independent exhaustive execution on all 40 published terms.
No unit was quarantined and no method failed the oracle. The counts
below include each scheduled unit once.

The generator assigns five mathematical families before retrieval. The
two cuts have seven and eight donors respectively after excluding an
earlier structural clone and future records. Each cut uses its own fresh
CPU learner trained once on those donors with seed 83 and an ordered
exposure receipt. Each method loads the same cut-specific weights and
starts with an empty fit cache. Retrieval sees 20 terms. Two first-cut
queries agree on every visible term and diverge thereafter. Every method
gets two fit opportunities per query under the same fast fitter and
1,000,000-unit solver limit. The verifier checks all recipients of a fit.

### Ranking and donor availability

Paired cells are **cut 1 / cut 2** throughout. Each family contributes
one query per seed, except that scale was already discovered before the
second cut. The cube has no eligible relative in either cut. Donor coverage is
therefore 4 of 5 queries and 3 of 4. The first four columns show the
rank of the first eligible donor. A range gives the observed extremes
over seeds. “Miss” means an eligible relative fell outside the returned
list. Recall columns give hit counts out of 16 and 12 donor-present
queries. Live retrieval returns at most three results, so its deeper
columns include no additional candidates. Template adaptation acts
after ranking and inherits the corresponding unedited order.

| Method | Scale | Shifted square | Constant | Piecewise | At 1 | At 3 | At 5 | At 20 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| current | 3/— | 3/4 | 1/1 | 1/2 | 8/4 | 16/8 | 16/12 | 16/12 |
| random | 1–3/— | 3–5/1–6 | 1–5/2–4 | 1–7/1–8 | 6/2 | 11/6 | 15/10 | 16/12 |
| shape | 1/— | 3/4 | 1/1 | 5/6 | 8/4 | 12/4 | 16/8 | 16/12 |
| body | 1/— | 3/4 | 5/6 | 7/8 | 4/0 | 8/0 | 12/4 | 16/12 |
| updates | 1/— | 3/4 | 5/6 | 7/8 | 4/0 | 8/0 | 12/4 | 16/12 |
| idf | 1/— | 4/4 | 1/1 | 2/2 | 8/4 | 12/8 | 16/12 | 16/12 |
| structure | 1/— | 4/4 | 1/1 | 2/2 | 8/4 | 12/8 | 16/12 | 16/12 |
| encoder | 4/— | 2/3 | 6/7 | 1/2 | 4/0 | 8/8 | 12/8 | 16/12 |
| writer | 2/— | 1/1 | 3/4 | 5/6 | 4/4 | 12/4 | 16/8 | 16/12 |
| combined | 3/— | 2/2 | 4/4 | 2/1 | 0/4 | 12/8 | 16/12 | 16/12 |
| live | 3/— | Miss/Miss | 3/3 | 2/1 | 0/4 | 12/8 | 12/8 | 12/8 |

Live scored 113 of 140 and 98 of 128 possible donor-query pairs before
returning the top three. Against exhaustive combined ranking, it lost the
shifted-square relative and gained the constant relative at depth three
in every seed and cut. Only the first two donors received fits. The
constant ranked third in live search, so that ranking gain produced no
direct rediscovery. Both live variants rejected a deliberately stale score
after a model-version change in all 16 scheduled checks.

### Verified outcomes at equal fit budgets

Each method spent 40 and 32 attempts across the four seeds. The fast
fitter handled 717 of the 936 attempts without escalation. The other 219
reached the solver. In all, 578 children fitted. “False friends” counts
attempts from an eligible family that failed to rediscover the query,
including failed fits. Diversity is the mean number of distinct fitted
structures per seed. Direct and other-entry counts include previously
unsolved entries only. A recipient can occur in both columns. Gains sum
the distinct union within each seed, while Unique counts each recipient
only once across all four seeds. Rates divide the summed gains by all
attempts, including failed fits.

| Method | Fitted | Solver | False friends | Diversity | Direct | Other | Gains | Unique | Gains per 1,000 fits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| current | 28/28 | 8/4 | 8/8 | 4/4 | 4/4 | 4/4 | 8/8 | 2/2 | 200/250 |
| random | 22/23 | 4/2 | 5/4 | 4/3.75 | 3/1 | 7/3 | 9/4 | 3/2 | 225/125 |
| shape | 32/32 | 0/0 | 8/4 | 4/4 | 8/4 | 8/4 | 12/8 | 3/2 | 300/250 |
| body | 28/32 | 0/0 | 4/0 | 2/2 | 4/0 | 8/4 | 8/4 | 2/1 | 200/125 |
| updates | 28/32 | 0/0 | 4/0 | 2/2 | 4/0 | 8/4 | 8/4 | 2/1 | 200/125 |
| idf | 20/16 | 16/12 | 8/4 | 2/2 | 4/4 | 4/4 | 8/8 | 2/2 | 200/250 |
| structure | 20/16 | 16/12 | 8/4 | 2/2 | 4/4 | 4/4 | 8/8 | 2/2 | 200/250 |
| encoder | 20/24 | 16/8 | 4/4 | 3/3 | 4/0 | 4/4 | 8/4 | 2/1 | 200/125 |
| writer | 28/20 | 0/0 | 4/4 | 2/2 | 4/0 | 4/0 | 4/0 | 1/0 | 100/0 |
| combined | 20/16 | 16/12 | 8/8 | 1/1 | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 |
| live | 20/17 | 16/8 | 4/4 | 2/2 | 0/0 | 4/4 | 4/4 | 1/1 | 100/125 |
| combined+adapt | 20/16 | 16/12 | 8/8 | 1/1 | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 |
| live+adapt | 12/8 | 24/17 | 4/4 | 1/1 | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 |

The current method rediscovered the constant query and found an
additional identity entry. Shape also rediscovered the scale query in
cut 1. A high rank alone did not imply transfer. The writer ranked a
shifted-square donor first in both cuts but never rediscovered that
query. Adapting a shared literal into a parameter changed 16/12 fits
under combined ranking and 24/17 under live ranking. Neither adapted
method produced any gain. Live adaptation lost the identity entry.

The random method produced 3, 2, 2, 2 gains in cut 1 and 2, 1, 0, 1
in cut 2, in scheduled seed order. Each other method had a constant
gain count within each cut. These are repeated decisions on the same
small families. Four seeds do not supply independent evidence of
generalization. The second cut repeats four first-cut queries.

### Cost on isolated pairs

The study alternated forward and reverse order. Only cut 1 seed 8 and
cut 2 seeds 19, 31 and 53 passed the CPU preflight and every arm's
isolation checks. Cut 1 seeds 19 and 53 and cut 2 seed 8 still showed
competing CPU activity after retry. Cut 1 seed 31 lacked consistent
process and cgroup CPU accounting. Only the four clean units contribute
times. Cut 1 has a single forward-order observation. Cut 2 uses medians
of three seed-level measurements, including both orders.

Refresh measures index construction once per arm. Query is the mean
cost per query. It includes proposal sampling for the structural and
learned arms, even when they discard the sampled proposal. The current,
random and shape arms omit that draw. The current arm repeatedly rebuilds
its donor bucket to draw without replacement. These measurements cannot
isolate the cost of a scoring formula. Fit is the mean time per attempt
for template editing and constant fitting. Active time includes refresh, queries, fits, universal
verification and publication. Process CPU covers the entire measured
arm including the independent oracle. Setup, model training and model
loading precede both clocks. Hourly figures scale each short active
interval to an hour and describe only this fixture. No equal-wall-time
stopping point was imposed.

| Method | Refresh ms | Query ms | Fit µs | Active ms per fit | Active ms | CPU ms | Gains per active hour |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| current | 1.68/0.40 | 0.199/0.328 | 41.9/51.8 | 11.91/14.88 | 119.1/119.0 | 102.1/108.4 | 60450/60497 |
| random | 0.33/0.41 | 0.049/0.020 | 132.0/46.3 | 11.26/14.35 | 112.6/114.8 | 102.3/103.5 | 95931/23466 |
| shape | 0.43/0.42 | 0.063/0.066 | 59.3/47.7 | 13.73/15.12 | 137.3/120.9 | 129.2/106.1 | 78639/59542 |
| body | 0.71/0.55 | 25.707/25.607 | 199.3/59.6 | 21.39/23.67 | 213.9/189.4 | 204.6/183.6 | 33664/19009 |
| updates | 1.50/0.42 | 26.130/27.539 | 55.3/94.2 | 20.92/23.29 | 209.2/186.3 | 206.3/183.7 | 34423/19320 |
| idf | 0.30/1.57 | 24.114/23.497 | 59.6/72.0 | 18.24/20.23 | 182.4/161.8 | 175.9/155.5 | 39480/44487 |
| structure | 0.33/0.35 | 23.200/31.506 | 53.4/69.2 | 18.87/27.32 | 188.7/218.5 | 184.7/205.9 | 38163/32946 |
| encoder | 0.33/0.34 | 25.605/20.966 | 77.3/59.0 | 21.75/23.64 | 217.5/189.1 | 206.4/174.7 | 33106/19037 |
| writer | 0.92/0.50 | 27.897/26.112 | 88.4/68.8 | 21.84/22.82 | 218.4/182.5 | 205.2/172.8 | 16487/0 |
| combined | 0.35/0.37 | 33.406/26.712 | 84.9/60.3 | 20.86/17.96 | 208.6/143.7 | 205.2/140.6 | 0/0 |
| live | 0.83/0.35 | 32.680/28.442 | 75.5/59.7 | 24.96/22.19 | 249.6/177.5 | 240.8/171.8 | 14422/20284 |
| combined+adapt | 0.46/0.32 | 29.261/26.071 | 313.3/78.7 | 19.52/17.66 | 195.2/141.3 | 189.5/138.0 | 0/0 |
| live+adapt | 0.32/0.32 | 30.588/29.088 | 206.8/121.2 | 19.66/21.39 | 196.6/171.1 | 194.2/161.1 | 0/0 |

Live took 2.10 times the current active time in cut 1 and 1.25–1.81
times as long across the three usable cut 2 pairs. Cut 2 active
milliseconds per attempt ranged from 14.74 to 17.23 for current, 15.07
to 15.52 for shape and 21.52 to 26.63 for live. The relative order of
current and shape changed across those pairs. Peak process
resident memory was 298.6 MiB across the study. This includes shared setup and
earlier arms. Per-method memory traffic and CPU pressure signals were
unavailable.

There were no routine training saves, online learning from rediscoveries
or sustained backlog in these trials. Improvements, durable alternatives,
indirect ancestry and later training use were not measured. A larger
independently labeled panel and longer equal-time runs with routine
saves would be needed to choose a new default. Keep exhaustive scoring
available for inspection and live scoring opt-in pending that evidence.

## Live retrieval as the archive grows

The preceding transfer experiment predates the bounded posting lists.
For a separate CPU diagnostic run `python study/live_scale.py` from this
specification directory with an optimized native build. This diagnostic
uses an untrained CPU learner initialized with seed 83, one Torch thread,
20 visible terms and one binding per entry. It repeats four structures
with different constants. The final eight IDs, two per structure, put
the queries at the far end of large posting lists. For each query the
writer prefix and the known structure agree. The reference scores the
same query against every other entry.

Live retrieval now installs prompts with the index. It replaces the rows
for changed entries at the next publication generation. The query sends
the target, up to 20 known structures and up to 20 writer proposals,
then reranks at most 20 candidates per channel. Candidate generation uses
rare structural features first, nearby visible values at four positions,
visible shape and writer token prefixes. Saved searches remain exhaustive.

| Entries | Previous max input bytes | Current max input bytes | Initial ms | One-entry refresh µs | Live ms | Exhaustive ms | Max shortlist |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | 16,082 | 387 | 2.39 | 30 | 37.8 | 52.8 | 29 |
| 512 | 135,448 | 394 | 19.98 | 34 | 43.9 | 69.0 | 40 |
| 4,096 | 1,156,153 | 414 | 206.95 | 42 | 102.0 | 5,930.6 | 40 |

Input bytes are compact JSON encodings of the arguments to the native
shortlist call, with and without the previous list of every other prompt.
The Python binding receives objects directly. These estimates exclude
native return values, allocation overhead and model traffic. Initial
construction includes the visible index. Refresh is the median of ten
single-entry replacements. Query costs are medians of eight runs,
including learned ranking. Process CPU readings on a shared host exclude
catalog I/O, database reads, verification and training. This diagnostic
provides no isolated wall-time or discovery-rate estimate.

| Entries | Common top 1 / 8 | Common top 5 / 40 | Common top 20 / 160 |
| ---: | ---: | ---: | ---: |
| 64 | 8 | 32 | 96 |
| 512 | 4 | 9 | 26 |
| 4,096 | 2 | 3 | 5 |

Each column counts the intersection of live and exhaustive top-k sets
summed over eight queries. At 4,096 entries the live shortlist recovered
only 3.1% of the exhaustive top 20 after reranking. Large groups of
aliases can hide strong learned matches beyond the candidate limits.
This stress case gives no estimate of relevance on real queries. Keep
live selection opt-in and use exhaustive scoring to inspect a saved
generation.
