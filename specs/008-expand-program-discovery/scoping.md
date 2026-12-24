# Evidence for planning Spec 008

These findings inform the [draft specification](spec.md). They do not select
a production index, alter qualification or authorize training changes. The
reference is [merged main at 18b930e4](https://github.com/grugnog/oeis-learn/tree/18b930e41ef9556022f1a16e3e7dde026abc126b).
The overnight data have not been analyzed yet.

## Recommendation

Use one evaluation per fitted program, starting with every usable entry. Keep
visible elimination separate from independent qualification and share execution
within each stage. Carry an answer across the boundary only if it is the same
frozen computation. Every recipient retains its own source, split and result.

**Compare implementations on the same exact matches.**
Start on CPU. Include queueing,
program execution and preparation in the cost. A faster index can lose overall
if it forces even a few expensive extra evaluations. Reserve HIP for the effect
on concurrent training after reducing the field locally.

## What the sources support

I reviewed the two supplied reports, the earlier scoping discussion, selected
primary papers and upstream implementations. The following distinguishes
transferable findings from hypotheses specific to this learner.

| Evidence | Consequence for this comparison |
| --- | --- |
| [Alien Coding, p. 9](https://arxiv.org/abs/2301.11479) and [QSynt's checker](https://github.com/barakeel/oeis-synthesis/blob/682607e7ba538ff0331dd2347d7e14921ad3278e/src/bloom.sml#L280-L315) evaluate once down a sequence tree, including terminals inside the tree. The checker starts at zero. [LODA's matcher](https://github.com/loda-lang/loda-cpp/blob/main/src/mine/matcher.cpp) indexes reduced sequences and allows backoff. | Keep a compact tree or grouped exact-key baseline. Preserve original signed indices and account for every group. Backoff and shifted inputs change the question being answered. |
| [Aguilera et al.](https://users.ece.utexas.edu/~garg/dist/p53-aguilera.pdf) follow all compatible branches. [Carzaniga and Wolf, p. 6 of the PDF](https://conferences.sigcomm.org/sigcomm/2003/papers/p163-carzaniga.pdf) count satisfied constraints. [Zhang et al.](https://www.vldb.org/pvldb/vol7/p613-zhang.pdf) compare partitioning and inverted lists on skewed subscriptions. | For a tested index keep recipients that omit it **or** match its exact value. Exploit groups with identical position sets. Compare whole layouts, a shared tree and position/value postings. |
| [Adaptive filter ordering, p. 3](https://arxiv.org/abs/1905.01349) uses cost divided by rejection probability. [Stochastic Boolean evaluation](https://arxiv.org/abs/1303.0726) assumes a product distribution for its guarantees. | Count both coverage and selectivity among survivors. Catalog terms are correlated. Measure actual reductions and execution costs before paying for an adaptive model. |
| [Roaring](https://arxiv.org/abs/1402.6407), [run compression](https://arxiv.org/abs/1603.06549), the [format specification](https://github.com/RoaringBitmap/RoaringFormatSpec) and [CRoaring](https://github.com/RoaringBitmap/CRoaring/blob/master/include/roaring/roaring.h) distinguish sparse, dense and clustered data. [SIMD intersection](https://arxiv.org/abs/1401.6399) considers unequal list lengths. | Compare sorted IDs, direct small lists, dense masks and library bitmaps with actual list sizes. Roaring's 4,096 threshold concerns one 16-bit container. It does not set the corpus crossover. |
| [PtrHash](https://arxiv.org/abs/2502.15539) addresses known keys. [DuckDB's join](https://github.com/duckdb/duckdb/blob/main/src/execution/operator/join/physical_hash_join.cpp) and [Polars' optimizer](https://github.com/pola-rs/polars/blob/main/docs/source/user-guide/lazy/optimizations.md) provide useful batch baselines. | An unseen output cannot become a match via hash or fingerprint alone. Use exact dictionary keys and measure staging, absent values, small batches and full joins. Storage and the hot lookup need not use the same engine. |
| [SourcererCC](https://clones.usask.ca/pubfiles/articles/SajnaniSourcererCCICSE2016.pdf) filters program clones using partial indexes. [MaSh](https://www.tcs.ifi.lmu.de/staff/jasmin-blanchette/mash2.pdf) weights rare mathematical features. [BM25 variants](https://andrewtrotman.github.io/papers/2014-2.pdf) were close on tuned text collections. | Start with interpretable rare subtrees and state updates. Compare against simple normalized overlap, exact loop fingerprints and [Tantivy-style BM25](https://github.com/quickwit-oss/tantivy/blob/main/src/query/bm25.rs). No evidence here establishes optimal field weights for this archive. |
| [Block-Max](https://research.engineering.nyu.edu/~suel/papers/bmw.pdf) needs valid score bounds. [Li and Mackenzie](https://jmmackenzie.io/pdf/lm23-sigir.pdf) describe workload dependence. [Seismic](https://github.com/TusKANNy/seismic) targets approximate retrieval. | Truncating features and quantizing scores changes the ranking. Compare to exhaustive scoring before claiming exact top results. Approximation can propose relatives, never establish numerical matches. |
| [RVSDG](https://arxiv.org/abs/1912.05036) represents loop-carried dependencies. [Anti-unification](https://arxiv.org/abs/2302.00277) extracts common structure. [Stitch](https://arxiv.org/abs/2211.16605) optimizes compression and [Leroy](https://arxiv.org/abs/2410.06438) adapts library learning to imperative programs. [Cranelift's design](https://github.com/bytecodealliance/rfcs/blob/main/accepted/cranelift-egraph.md) distinguishes effects from pure expressions. | Try typed common templates over a shortlist. Preserve shared variables, loop roles, scope, types and effects. A structural hole is not necessarily a legal constant slot. A retrieval normalization cannot justify executing a replacement. |
| [Synchromesh](https://gpoesia.com/papers/poesia2022synchromesh.pdf) selects examples for generation. [IntSeqBERT](https://arxiv.org/abs/2603.05556) tests numerical representation and prediction. [Coupled program edits](https://arxiv.org/abs/2606.13799) examine search when multiple fields must change before scores move. | Compare the existing encoder and writer as separate signals and try coordinated edits. None of these papers establishes a discovery gain or an allocation rate here. |

### Corrections to the research proposals

- In the proposed visible filter, an empty common group returns before the
  rare-offset step. This can lose an entire set of solutions. Schedule even
  disjoint groups. A costly group can wait only if the work remains recoverable.
- A short visible prompt is not a short complete source. The [actual split](../../crates/oeis-core/src/catalog.rs)
  reserves half of short sources. Ten visible terms can belong to a qualifying
  20-term entry. Do not apply a 20-visible-term eligibility mask.
- The report's example index window, assumed 55% unique keys, switch thresholds,
  bandwidth estimates and archive sizes are unmeasured. The 1,300/s figure is
  submissions, not a measured rate of fresh qualification jobs.
- The existing [visible index](../../crates/oeis-core/src/matching.rs) groups exact
  position lists and value digests with bounded examination. It occasionally
  tries one alternative layout. The [runtime](../../crates/oeis-core/src/runtime.rs)
  already shares indexed values. Count incremental work saved after existing
  cache hits. Equivalent visible outputs do not establish equivalent continuations.
- The proposed shared verifier describes a growing fuel allowance but its
  example uses a fixed per-term limit and finishes at a cap. Test recovery and
  explicit unresolved states. Multiple workers need not wait behind one
  exceptionally expensive recipient when their positions diverge.
- A single mutable archive row number is not a stable identity for a structure,
  binding or publication. Recompute model-dependent rankings at a pinned model
  version. Updating collection statistics can invalidate cached scores and
  pruning bounds. Preserve a deterministic tie-break and a reproducible snapshot.

## Small local checks before planning

### Larger positions are valuable when they cover the same candidates

The prior visible-only solver export and its reference fit receipts supplied
339 verified bindings from incoming requests and 604 from archived successes.
There were 939 distinct bound programs, 2,442 prompt groups, 80 position layouts
and 35 distinct signed positions from −3 to 31. The panel is small, enriched for
successes and underrepresents rare offsets. These are **visible** results.

For each bound program, evaluate each distinct position once to build a truth
table. Compare each filter with exhaustive equality on all 2,302,806 pairs.
A non-value cannot satisfy a required position. All methods below recovered
the same 708 visible pairs. Of 26 other-entry matches, 23 had only 1, 2 or 6
visible terms. None of those counts establishes independent qualification.

On the 339 incoming cases, the position effect is measurable.

| Single probe | Prompts with that position | Mean surviving prompts among all 2,442 | Mean surviving prompts among the same 1,923 that have both positions |
| --- | ---: | ---: | ---: |
| 7 | 2,345 | 110.32 | 10.09 |
| 18 | 1,965 | 481.85 | 4.84 |

The larger position eliminated more when both were available. Across the full
panel, 477 prompts lacked position 18. A later **known** output is particularly
attractive because it may discriminate well at no additional execution cost.

Start with all outputs already required to score the original prompt. Simulate
which **additional distinct positions** would be requested for the 339 incoming
cases, beyond the 4,666 source evaluations. Counts exclude qualification,
preparation, scheduling and the cost of choosing a probe.

| Next position among survivors | Extra calls | Relative to source calls |
| --- | ---: | ---: |
| Smallest required index | 868 | 18.6% |
| Largest required index | 1,477 | 31.7% |
| Most recipients covered, ties by more distinct outputs then smaller absolute index | 473 | 10.1% |
| Most recipients covered, ties by larger index | 460 | 9.9% |
| Coverage times estimated rejection divided by a modest cost penalty | 386 | 8.3% |

For the last row, multiply the current number requiring the index by
`1 − sum(p(value)^2)`, with frequencies among all prompts requiring that index.
Divide by `(1 + abs(index))^0.4`. This is an illustrative prior, not a fitted
execution model. The candidate programs need not follow catalog frequencies.
Test this ordering against a cheap static order and actual time spent per probe.
A large position that exhausts fuel can cost far more than several early probes.

### Batch engine check

Use one exact integer-to-ID dictionary and a reserved absent-output ID.
Build one packed key per program and layout in the layout's signed position
order. Join on layout and key. All 75,440 query keys and the catalog side were
materialized before timing. Verify the complete returned pairs on each run.

| Single-thread operation for all 943 programs | Median process CPU time | Range |
| --- | ---: | ---: |
| DuckDB 2.0.1 in-memory join and fetch | 9.59 ms | 5.42–17.98 ms |
| Polars 2.2.0 in-memory join and fetch | 10.13 ms | 3.95–14.78 ms |
| Dictionary lookup in Python | 14.23 ms | 9.98–29.44 ms |
| Building the query keys in Python, separately | 203.78 ms | 178.95–351.11 ms |

Eleven timed, shuffled passes followed two warm-ups. Dense integer masks and
PyRoaring 1.2.0 also reproduced the pairs without layout packing in a separate
Python-driven loop. These numbers exclude compilation, executing the programs,
database loading and data-frame construction. Both joins are plausible for
batch replay. Their ranges overlap, the setup dominates, and neither timing
predicts single-program latency. A native benchmark and the impact on concurrent HIP training remain open.

### Long verification and partial credit

At the pinned revision, A317439 and A317440 have 245,051 and 245,060 terms.
Reconstructing the published files from the fixed definitions reproduced their
recorded digests. Five stored formulas that pass 10,001 positions first disagree
at index 11,362. For four loop-based examples, 16 geometrically spaced probes
each produced values at 17/64 positions at 16 million fuel. Retrying only fuel
exhaustions raised that to 45/64 at 64 million and 64/64 at 256 million. All
64 returned values were wrong. A separate correct identity loop went from
6/16 to 13/16 to 16/16. Use these tiers as diagnostic examples only.
A late failure brackets the first error. Binary search is unsound because values
can agree again. A later success certifies only that position.

[Training](../../src/oeis_learn/learning.py) already multiplies the example
loss by `held_out / (held_out + 80)` after an eligibility check. With 20 visible
terms, a program failing just after 5,000 matches would get 98.4% weight if
mismatches were admitted. It could crowd out a correct recurrence, especially
when a simple prefix coincides across many entries. Hidden failures influencing
edits would also compromise the evaluation boundary. Retain the gate and
continuous weighting. Measure visible-only correction and how many new
eligible entries actually get sampled. Only sampled examples affect an update.

### Rewrite opportunities

The older targeted export contained 1,335 records and 1,043 distinct selected
structure/binding pairs. Reapplying the current 27 rules produced a different
structure in 921 cases. This sample deliberately includes older and rejected
rewrites. **No equivalence, safety or population rate is implied.** After
normalization, a syntax scan found overlapping candidates.

| Remaining pattern | Pairs | Boundary to test |
| --- | ---: | --- |
| Control assignment immediately before a return that does not read it | 438 | A conversion may still trap |
| Declared local with no other textual use | 100 | Local initialization changes the fuel boundary, including A096053 |
| Loop assigning an expression with no local reads | 31 | Zero iterations, guards, later reads and execution limits |
| Absolute-value selection idiom | 27 | Nonnegative does not imply within the control range |
| Selection with identical arms | 5 | Evaluating its condition may fail |

For example, A005843 repeatedly assigns twice the index inside a loop. Test
whether a guarded single assignment is safe and cheaper. Preserve the zero-trip
case and invalid inputs. In A342168, the absolute-value expression can exceed
2,147,483,647. The [merged cast rules](../../crates/oeis-core/src/simplify/casts.rs)
try `control-literal` before `literal-neutral` for zero and one. The proposed
larger synthesized literal limit does not exist on this revision. Measure the
actual rejections before designing any limit.

### Input identity

These digests and the study ID identify the private inputs. This PR
contains no uploaded archive records, training weights or exported prompts.

| Input | Digest |
| --- | --- |
| Visible fit requests and archived templates | `2fba03c08217396624d3e82c28ea3ff2be26a8992f96bc2c7312fe0c21b44ba7` |
| Reference solver study ID | `750540e469f415adcbf6f5056a1f1a70c34f8217a882096e8763c1a4034f427a` |
| Older rewrite sample | `bbdefdabddedc60cdf7dca97f234fafd45618a457ca61b3d015642db7bf56ca5` |
| Older catalog sample | `230d82937496bf1abf9e66923614e14b759caadf016e5049a5d3fa36d04a20e3` |

## Comparisons still needed

1. **Universal checks first.** Freeze an exact independent oracle. Compare
   grouped layout lookups, a shared-position tree and a compact inverted index
   with direct row checks for small survivors. Compare small sorted postings
   with dense and Roaring representations. Include DuckDB and Polars in bulk
   replay with preparation counted. Treat the current limited matcher as a cost
   reference only. Include missing positions, large integers, constant outputs,
   high fan-out, failures and expensive rare groups. Measure first-probe survival,
   work after target outputs, time per stage, peak memory, traffic, latency
   percentiles, cache reuse and outstanding work under concurrent load.
2. **Independent qualification.** Compare single and grouped checks with the
   same frozen programs and sources, cold and warm. Include progressive fuel,
   ordered continuation, late witnesses, safe suspension, changed bindings,
   stale reviews and restarts. Measure new checks per unit of work. Prioritize
   resolving promising long matches over maximizing submissions.
3. **Structural retrieval.** Test exact loop updates, weighted subtree overlap
   and sparse ranking. Compare with learned sequence similarity and writer
   likelihood separately, then combine. Start with A397776/A345887 and
   A277614/A362276/A362281 as hypotheses. Validate family labels independently.
   Freeze donors before the withheld discoveries and exclude related bindings
   that would reveal the answer. A model trained on those solutions cannot
   establish blind rediscovery. Track recall at 20, distinct families, time,
   explanation accuracy and verified gains per 1,000 fits versus current donors.
4. **Policy and simplification.** Establish overnight deltas by settings period.
   On equal-work replays try mature independent draws around 5–10% versus the
   current 100%, retaining bootstrap exploration. Test stateful edits at 12.5%,
   25% and 50% of eligible opportunities and two or occasionally three coordinated
   changes on 5–10% of attempts. Treat these numbers as trial candidates.
   Revisit long loops and simplifier opportunities on the new sample before
   opening the reserved partition. Require full bound comparisons for changed
   rules. Reopen [fitting](../007-optimize-discovery-throughput/solver-results.md),
   normalization, checkpointing and [caching](../007-optimize-discovery-throughput/shared-execution.md)
   when costs change materially.
5. **Workstation last.** Use the same inputs and alternate run order. Keep CPU
   time, wall time and noise estimates separate. If workstation contention can
   reverse the local choices, combine finalists in one resumable command and
   one upload, targeting 5–10 measured steady-state minutes per necessary arm.
   Report ramp separately and include routine pauses. Use normal training to
   observe longer-term yield. No extended independent-draw trial is proposed.

## Collect the overnight run

Run from the workstation checkout with Python 3.11 or newer after the final
save. No checkout switch, package install, profiling or accelerator run is
required. This temporary planning tool lives outside the application.

```bash
git fetch origin 008-expand-program-discovery &&
git show FETCH_HEAD:specs/008-expand-program-discovery/collect.py | python3 - --with-model
```

The [collector](collect.py) uses `OEIS_RUN` or `~/oeis-state` and
`OEIS_CATALOG`, the managed catalog path or `~/oeis-corpus-001`. Options
`--state`, `--catalog` and `--out` override these. Choose a new output directory
outside both source trees. It reads the completed publication in a read-only
transaction. Progress can be newer. A live run may experience I/O contention or
retain a larger write-ahead log. Prefer collecting after the overnight run.

Upload the separate ZIPs from the printed `~/oeis-008-*` directory. Each is
under 30 MiB. The manifest is written last. Records use JSON Lines except the
optional scoring weights. No full checkpoint, optimizer, database or entire
b-file collection is exported.

| Prefix | Contents |
| --- | --- |
| 00 | Counts, omissions, revision, publication identity, reported length histogram and SHA-256 digests |
| 01 | Up to 33 completed saves and sampled progress over the last 30 hours of logs, plus execution rules |
| 02 | Every published member as generation, entry and selected structure, for structural retrieval |
| 03 | 12,000 uniformly sampled members where available, plus overlapping loop, cast, size, named, recent and rewrite strata. Includes assignments, visible prompts, origins, results and available original/replacement forms |
| 04 | Indexed visible entries as entry, original indices and exact decimal values, verified against the saved layout and digest. Missing rows are counted |
| 05 | Qualification-only selected source pairs, up to 32 authenticated files or 36 MiB of raw sources, preferring named cases and capped recipients |
| 06 | Optional compact scoring companion for the published generation. Omit `--with-model` to exclude it |

Use the uniform sample for prevalence. Group related originals and replacements
together when finalizing held-back sets. Keep qualification outcomes, the length
histogram and file 05 out of search. Archive cases do not sample failed incoming
fits. Retain the earlier incoming request panel as a separate population.
Do not infer missing hardware utilization or per-job service timings from
ordinary progress. Remove the collector at closeout once its role is complete.
