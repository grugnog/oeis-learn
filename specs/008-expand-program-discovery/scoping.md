# Evidence for planning Spec 008

These findings inform the [draft specification](spec.md). They do not select
a production index, alter qualification or authorize training changes. The
reference is [merged main at 18b930e4](https://github.com/grugnog/oeis-learn/tree/18b930e41ef9556022f1a16e3e7dde026abc126b).
This is the initial scope review. The [overnight analysis](measurements.md)
and [research decisions](research.md) supersede its preliminary estimates.

## Recommendation

Start with the highest-risk change. Treat the catalog as the input to each
fitted program. Keep evaluating until no entry needs another value or work has
been saved for continuation. Let the original prompt identify who proposed
the program. Give each qualifying recipient its own evidence and a chance to
teach the model, including when the program fails the prompt.

Choose the design that resolves the most useful work at equal coverage. Include
preparation, queueing, execution and publication. A faster lookup can lose
overall if it forces even a few expensive extra evaluations. A slower submission
rate can be worthwhile if it resolves more discoveries or removes false successes.

## Scope review against the original discussion

| Work from the discussion | Commitment in the draft | Acceptance evidence |
| --- | --- | --- |
| Universal multi-sequence evaluation | Replace separate admission paths. Cover every fitted program, recipient and layout. | FR-001–006, SC-001–003 |
| Concurrent corpus access | Compare replacement storage and indexing designs, including a shared tree and bulk query engines. | FR-022, SC-008 |
| Shared qualification and feedback | Reuse execution and simplification. Report independent outcomes, credit and actual training use. | FR-003–006, FR-010, SC-002, SC-007 |
| Long b-files and progressive fuel | Probe for late failures, resume ordered verification to source end and retry expensive terms. | FR-007–011, SC-003 |
| Historical discoveries | Deliver both an on-demand audit and ongoing opt-in requalification and re-simplification. | FR-011–014, SC-004 |
| Weight-based discovery | Implement encoder similarity and writer likelihood, explain related entries and programs in the CLI and generate proposals. | FR-017–019, SC-006–007 |
| Structural cousins | Index shared computation across the archive and transfer, refit and edit relatives. | FR-017–019, SC-006–007 |
| Independent draws | Keep bootstrap exploration. Reclaim mature capacity and measure direct and indirect effects. | FR-020, SC-007 |
| Stateful mutation | Try more edits and children requiring multiple coordinated changes before fitting. | FR-019–020, SC-007 |
| Simplification | Analyze current discoveries, implement safe reductions, resolve redundant rules and test on reserved bindings. | FR-015–016, SC-005 |
| Fitting and proposal normalization | Revisit costly fit families and the cost of preparing proposals under changed traffic. | FR-022, SC-007–008 |
| Memory, checkpoints and caches | Measure allocation, persistence, reuse and duplicate work together with their consumers. | FR-021–023, SC-008–009 |
| Integrated validation and removal of old paths | Migrate valuable state, retire replaced code, retain useful measurements and minimize device time. | FR-021–025, SC-009–010 |

**What survives a redesign.** Keep discovery evidence, trained weights, complete
recovery, scientific controls, CPU and GPU operation, the three decoders, worker
sizing controls, monitoring and detailed `profile-hip`. A one-time migration and
historical replay at a pinned revision are acceptable. Test the migration on a
copy and keep the old save usable until the new one is durable. Old queue
boundaries, cache layouts, direct-only and limited matching modes, schemas and
configuration names have no claim on the new design. Document what replaces
each retired control. Avoid assumptions about unified CPU/GPU memory.

### Limits to revisit in the merged learner

- **Recipient coverage.** The [index](../../crates/oeis-core/src/matching.rs)
  truncates examination to a budget. [Admission](../../src/oeis_learn/run.py)
  then skips recipients after four submissions per probe or when the available
  share of [eight slots](../../src/oeis_learn/__init__.py) fills. Replacing just one
  of these limits still loses work. Bound work in flight and retain the
  continuation for every unfinished group. A cache eviction must be harmless.
- **Length.** The 10,001 ceiling affects [source reads](../../crates/oeis-core/src/catalog.rs),
  [comparison inputs](../../crates/oeis-core/src/comparison.rs),
  [worker messages](../../src/oeis_learn/native_workers.py) and
  [saved evidence checks](../../src/oeis_learn/qualification.py). The old
  bands also affect [score](../../crates/oeis-core/src/score.rs), admission,
  [monitoring](../../scripts/monitor-progress.py) and
  [profile review](../../scripts/profile_review.py). Trace a long success
  and a late failure all the way through these responsibilities. A local
  chunk size may bound work in memory without limiting total coverage.
- **Scientific and safety boundaries.** The fixed visible split, 20 consecutive
  matches, held-out support, independent verification and candidate containment
  follow the constitution. Keep them. Ratified constitution 4.0.0 extends
  the qualifying window. Scope fuel and memory limits to candidate execution.
  No observed fuel tier sets a study deadline.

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

## Local comparisons still needed

### Universal evaluation and qualification first

Use independent per-entry checks under the proposed policy as the correctness
reference. Compare candidate designs on identical fitted programs and sources.
Use the existing SQLite-backed Rust matcher to quantify today's costs and
omissions. Its admission policy skips work and cannot establish equal coverage.

- Compare grouped exact lookups, a shared-position tree with internal
  terminals and an inverted index with direct checks for small survivor sets.
  Test sorted lists, dense masks and Roaring where the distribution warrants.
  Include resident or memory-mapped visible data and frequently used source
  terms. Compare DuckDB and Polars with preparation included. Consider a native
  serving index plus separate bulk analytics if the access patterns differ.
- Test concurrent readers, duplicate requests and cold and warm caches. Include
  constant zero, huge groups, signed sparse layouts, wide values, expensive
  outliers and no matches. Compare ordered, high-index and cost-aware probes.
  Measure eliminations per probe, additional calls beyond the prompt, queue
  age, completion latency, memory traffic, peak memory and time by stage.
- Compare grouped work with independently scheduled checks. Reuse current
  verdicts, suppress duplicate in-flight work and share identical frozen outputs
  from visible scoring where safe. Vary grouping and scheduling to protect new
  discoveries and make progress on deferred groups. Test worker loss, changed
  bindings, stale reviews, interrupted saves and replay.
- Compare ordered verification with deterministic geometric or adaptive tail
  probes. Measure mismatches found early, actual first failures, additional
  verified terms and resolved versus exhausted attempts per fuel increase.
  Include correct expensive controls. Sparse success never fills a gap.

### Discovery and feedback

Compare normalized loop fingerprints, weighted subtree overlap and sparse
ranking across the archive. Normalize local names and parameter numbering.
Recognize common accumulator updates with different initial conditions,
constants or returns. Algebraically related fragments can suggest neighbors.
They cannot justify a rewrite. Test encoder similarity and writer likelihood
alone and together with structure. Treat A397776/A345887 and
A277614/A362276/A362281 as hypotheses to label independently.

Measure donor availability, rank, recall at useful result depths, explanation
quality, latency and verified gains against current donors. Freeze donors and
weights before the withheld discoveries. Exclude bindings that reveal the
answer. A model trained on those solutions cannot establish blind rediscovery.
Include unsolved targets, stale weights and searches with no model available.

Use overnight deltas by settings period to select a few informative CPU replays.
Compare fixed versus maturity-aware independent draws and redirect effort to
stateful edits and structural transfer. Use the same saved parents and seeded
edits. Fit the final child even when an intermediate edit would score poorly.
The suggested 5–10% mature draw rate, 25% or 50% stateful share and occasional
two or three edits are hypotheses. Choose values from observed costs. Avoid a
full grid or extended independent-draw study. Separate ancestry, proposal
source and recipient route. Count actual training use alongside eligibility.

### Simplification and system costs

Survey uniform and targeted samples, including long extensions and complex
loops, before opening the reserved partition. Test interval and sign proofs
for absolute-value idioms and intermediate expressions, loop liveness, unused
declarations, repeated assignments and literal-rule consolidation. Include the
named examples in the collector. Check both bounds of conversions and changes
in initialization fuel. Compare every changed binding over its full window.

Revisit [fitting](../007-optimize-discovery-throughput/solver-results.md) on
expensive incoming families. Compare a targeted native fitter with fallback
against the current fitter and Z3. Measure overhead, avoided solver work and the
effect of different valid constants on qualification. Reassess Rust proposal
normalization after allocation changes, retained-state allocation, incremental
save and restore, decoded data reuse and [duplicate execution](../007-optimize-discovery-throughput/shared-execution.md).
Use measured costs to decide which prototypes warrant building. Record why
each change was kept, replaced or dropped. A local slowdown can enable a larger
combined gain. Retire experimental code after selection.

## How to judge evidence

| Situation | Required response |
| --- | --- |
| Contradiction with independent execution, hidden-data leakage, lost work, duplicate credit or unsafe rewrite | Block the affected change. Preserve the counterexample and unaffected results. Correctness takes precedence over speed. |
| Bounded candidate exhausts fuel or a group fills the available queue | Record the reason and make unfinished work recoverable. Apply backpressure and continue other work. Never convert exhaustion to a wrong answer or a success. |
| Actual safety hazard, corrupt input or mismatched identities | Stop the affected work safely. Keep trustworthy observations separate and identify which conclusions are unavailable. |
| Time or space estimate exceeded, low utilization, growing backlog, noisy timing, small sample, no new solves or slower result | Report actuals and uncertainty. A completed measurement stays complete. Avoid automatic failure, extension or repetition. |
| Operator stops early or an optional signal is missing | Save the completed portions and mark gaps. Limit claims to the available evidence. Resume only compatible work if the missing answer matters. |

Only correctness, integrity, safe execution and operator controls justify hard
stops. Continue independent work where safe. Record the basis and scope of
any new bound before implementing it. Use the existing measurement tools where
possible. These checks do not require building a new benchmark controller.
Fixture sizes, historical limits, trial values and suggested durations never
become automatic acceptance checks. An inconclusive comparison cannot justify
a new default on its own. Present the benefits, costs and uncertainty for review.

## Minimize workstation time

1. **Default to no dedicated HIP run.** Use existing captures, CPU tests,
   matched replay and synthetic stress cases. Separate CPU time, elapsed time
   and noise. Use one workstation CPU replay only if local data cannot resolve
   a full-corpus question. Bundle it with any necessary device check.
2. **Identify the decision first.** For example, could CPU memory traffic starve
   the GPU enough to reverse a selection? Reuse comparable inputs, settings,
   hardware and prior measurements. For changed device behavior, try a focused
   smoke test. For contention, use the shortest replay that exercises overlap.
   Run only the selected path unless a fresh control is necessary to interpret
   it. Avoid a full decoder matrix, profiling sweep or saturation search.
3. **If device evidence is needed**, combine the remaining questions in one resumable
   command and one compact upload. Estimate setup, restore, warm-up and measured
   time separately. The earlier 5–10 minutes was a rough estimate for the
   combined steady-state window. Use less when sufficient. Report startup
   separately, include routine pauses and show progress, backlog, worker
   pressure, GPU use, completed checks and update rates. Save partial results.
4. **Stop when the question is answered.** Use ordinary training for longer-term
   yield. Before requesting another run, identify the unresolved decision,
   why existing evidence cannot answer it, expected added time and the shortest
   discriminating test. A slow or inconclusive result triggers no automatic rerun.

## Collect the overnight run

Run from the workstation checkout with Python 3.11 or newer after the final
save. No checkout switch, package install, profiling or accelerator run is
required. This temporary planning tool lives outside the application.

```bash
git fetch origin 245386b04a1d011b78bbe9e54faa7c2d012cf84d &&
git show FETCH_HEAD:specs/008-expand-program-discovery/collect.py | python3 - --with-model
```

The [collector](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/collect.py) uses `OEIS_RUN` or `~/oeis-state` and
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
ordinary progress. The collection sizes limit sampling and transfer only.
Use the manifest to describe coverage. The temporary exporter skips a scoring
companion over 20 MiB and stops export for a single JSON record over 25 MiB.
An export problem can be addressed from the same saved inputs. Missing samples
narrow the relevant analysis without requiring a fresh training run. The collector is preserved at the revision above.
