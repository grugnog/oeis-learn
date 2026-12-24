# Phase 0 — Design decisions and alternatives

Read together with the [generation 29 evidence](measurements.md), [initial
investigation and primary links](scoping.md), [specification](spec.md) and
[ratified constitution](../../.specify/memory/constitution.md). The technical
choices below give the implementation a starting point and an explicit way
to change course. Behavioral defaults remain subject to maintainer review.

## 1. Use an exact visible index beside the catalog

**Decision.** Build a versioned read-only Rust index, shared across processes
by file-backed pages. Intern canonical arbitrary-precision signed integers by
exact equality. Use small dense IDs only inside a snapshot, with a recorded
width, an explicit absent result and checked offsets. Sort entries by complete
position layout and, within each, lexicographically by the values in a shared
probe order. Store contiguous columns, terminal ID ranges and the original
row order. Use lower/upper bounds to narrow a range without materializing
all prefixes. Evaluate a later position early when it is cheap and separates
the remaining candidates. Select one representation by equal-coverage replay.

**Rationale.** The submitted *Universal Multi-Sequence Evaluation Architecture
for oeis-learn* usefully separates visible matching from joint checking and
emphasizes correlated filters, compact integer keys and reuse. The full sample
has 633 layouts, 87% singleton position/value keys and 92 disjoint intervals.
[Alien Coding, p. 9](https://www.alphaxiv.org/abs/2301.11479)
shows how a program can encounter multiple terminals on a sequence tree.
Our explicit signed positions, holes and more than one binding per solution
require keeping layout and terminal identity. A flat lexicographic index
implements a compact prefix tree without a node per integer. Neither a
fixed common range nor the end of one path settles unrelated entries.
The report's early return when the common group empties would miss them.

**Alternatives.** Time a real inverted index as the challenger. For position
`i` with value `x`, update live IDs to `(live − requires[i]) ∪ (live ∩ equals[i,x])`.
Try inline/sorted postings for rare keys and dense or Roaring containers for
large lists. [Roaring, p. 2](https://www.alphaxiv.org/abs/1402.6407) gives
a space crossover for a 16-bit container. That does not set a global threshold.
Calibrate the switch to direct rows with the actual workload. Compare a
compressed trie if repeated range searches dominate. A single pivot with
independent row checks was expensive locally. DuckDB and Polars are credible
bulk controls on identical packed data, especially for review. Include
conversion, staging and small batches before choosing a new dependency.
The [preliminary join experiment](scoping.md#small-local-checks-before-planning)
did not demonstrate a reason to convert the corpus. Preserve the authenticated
objects and inventory as the source of truth for any index.

## 2. Optimize which calls happen, then who executes them

**Decision.** Give each frozen binding a shared evaluation with a visible
result table. Score every origin position. Use cheap known values, then
a static order based on interval endpoints and coverage, with a general
coverage order for sparse layouts. Compare conditional reordering using
observed survivors rejected per unit of visible cost. Batch independent
bindings. Continue expensive groups in slices with age-based service. Cache
a complete visible match set, including a proven empty set, keyed by
executable, execution policy and visible snapshot. First measure contemporary
repeat rates and saved calls versus memory traffic and verification cost.

**Rationale.** Most entries are touched by four probes, while some have no
small index. Picking the largest index first increased total work in local
tests. [Adaptive filter ordering in Spark, p. 3](https://www.alphaxiv.org/abs/1905.01349)
supports considering cost and selectivity together. Here a probe also leaves
entries without that position untouched. Estimate rejection only among
affected live entries and include decision overhead. No static 20-visible
filter, offset cutoff, learned negative, collision-only lookup or silent
micro-budget rejection is sound. Only a certified contradiction for the
particular binding may prune a recipient without evaluating its value. Keep
the exhaustive implementation as a small independent test oracle.

**Alternatives.** Compare a worker owning one binding to completion with
continuations dispatched across workers by position demands. Prefer local
ownership while it amortizes compilation. Hand off enough work to avoid
blocking short checks behind a single long loop. Test coalescing overlapping
in-flight requests, a compact spillable value table and the current shared
cache with warm, cold and repeated bindings. Do not introduce one IPC message,
SQL lookup or durable write per term. A wider shared-memory service is justified
only if measured savings survive serialization, contention and checkpointing.
The [previous design](../007-optimize-discovery-throughput/plan.md)
motivate keeping the existing Rust supervisor, autoscaling and pooled Wasmtime
as the comparator. An unbounded queue merely postpones overload. Slow intake
when the continuation store is full, and preserve the exact undrained work.

### A rejection-only arithmetic filter merits a separate decision

**Decision.** Test an optional precheck for the verified arithmetic subset
of loops before committing to expensive calls at distant visible indices.
Check a necessary property of **any** returned integer against the live
visible targets at that position. Preserve all other candidates and run the
ordinary path on unsupported, ambiguous or expensive cases. A cycle permits
jumping only when the entire abstract state determining future updates is
equal, including the counter phase, constants and control dependencies.

**Rationale.** The [large-index experiment](measurements.md#large-index-stress)
found that even the best simple probe schedule faces frequent fuel exhaustion.
The separate filter cut forced-call CPU time by more than half on a selected
loop panel. [Inductive Program Synthesis via Iterative Forward-Backward Abstract
Interpretation, pp. 4, 8](https://www.alphaxiv.org/abs/2304.10768) supports
pruning by proven infeasibility and explicitly leaves loop effectiveness open.
The local experiment motivates a narrowly checkable proof. The proposed
filter could silently lose discoveries if wrong.

**Alternatives.** Start unfiltered. Compare cheaper range and divisibility
checks, an independently checked residue certificate and direct bounded
execution. Require review before enabling any proof-based exclusion. Never
classify resource exhaustion as mismatch, infer a positive, approximate a
comparison on residues, use this for direct scores, or skip required ordered
WASM qualification. Clear dependent match sets and requeue affected work
on invalidation. See the [evaluation contract](contracts/evaluation.md).

## 3. Separate the visible split, source coverage and execution budget

**Decision.** Pin the existing visible prompt by exact positions. Stream
every authenticated b-file pair in source order, including positions before
the main entry's offset if present. Keep an explicit visibility map. Validate
the published source and the prompt's consistency with it. Separate verifier
storage and APIs from the search view. Coalesce next requested indices across
recipients. Try a few later checks in the verifier when cost permits. A known
disagreement denies credit at once. Resolve earlier positions in order.
Use prefix-dependent per-input fuel and a finite retry schedule recorded
with the evidence. An exhausted schedule suspends that obligation pending
a revised allowance. Other work progresses.

**Rationale.** [Learning Program Synthesis for Integer Sequences from Scratch,
Fig. 7](https://www.alphaxiv.org/abs/2202.11908) tests additional b-file
terms on a restricted population. The [five local late failures](scoping.md#long-verification-and-partial-credit)
show why the full window matters here. A wrong value need not stay wrong.
Binary search for the earliest failure is unsound. Probe success fills just
that pair. A larger budget can change the outcome of a timed-out call.
Calibrate on returned values, CPU cost, fuel recovery, spill volume and
deferred ages, including the earlier 16/64/256 million fuel controls. The
report's fixed per-term example and terminal cap cannot meet v4. A branch
that never recovers remains visible and resumable. Finite execution limits
are independent of a study's duration or scientific usefulness.

**Alternatives.** Independent verification remains the oracle and cost
baseline. Compare streaming merge of current heads against bounded look-ahead
on actual positions, plus sequential versus geometric tail probes. Keep
ordered coverage in either case. A per-entry endpoint plus a count cannot
prove which sparse positions were checked. Use versioned source descriptors
and ordered chunk receipts. Reuse a compatible prefix only after verifying
identity and order. A main-entry-only match is limited evidence. Report
missing and inconsistent files separately.

## 4. Migrate claims individually and publish current membership atomically

**Decision.** Build a new stopped-save generation alongside the untouched
source. Keep immutable observations and a replaceable projection of current
eligible bindings. Reconcile all alternatives and their training, archive
and donor projections together. Carry forward independently proven complete
sources under an explicit v4 receipt. Keep incomplete or disputed results
historical. Preview losses before activation. Use one publisher, shared by
training, manual review and opt-in persistent maintenance, with versioned
compare-and-swap and durable progress.

**Rationale.** Most sampled exactly-10,001 cases already reached the recorded
end. Conversely, two entries account for most of the potential extension
work on the selected long files. Give one promising visible-based candidate
per affected entry an early turn within the capped class, then rotate
through every remaining binding. Choose by stable visible-only criteria,
age and identity. An old result cannot substitute for a current audit.
Existing [state](../../src/oeis_learn/state.py) and [compaction](../../src/oeis_learn/compact.py)
retain first memberships by structure. A later alternative can be the only
survivor. Reconstruct the full set from evidence and lineage, checking
missing history explicitly. A stale completion must never resurrect credit.

**Alternatives.** Reject wholesale grandfathering, blanket distrust of reusable
evidence, rewriting the original archive and a compulsory full sweep at startup.
Compare incremental deltas plus a compact current snapshot against a full
rebuild oracle. Keep old readers only in the producing revision or isolated
one-way import. Existing weights cannot be untrained by deleting a record.
Maintain historical replay and expose the prospective effect on active training.

## 5. Retrieve relatives through independent structural and learned channels

**Decision.** Reuse the Rust typed program tree. Canonicalize names by scoped
definitions and uses. Extract ordered whole loop bodies, individual updates,
typed subtrees and loop-carried read/write dependencies. Preserve bounds,
initializers and returns as separately scored context. Keep both literal-aware
and typed abstract views, repeated-hole identity and exact feature keys.
Weight uncommon features by document frequency across distinct entries.
Start with IDF-weighted intersection over union. Index all forms, then group
by recipient for entry queries. Use exact, explained per-channel ranking as
the offline reference. Compare fusion by reciprocal rank with learned
scores alone, structural scores alone and simpler controls.

**Rationale.** The report *Structural Cousin Search for oeis-learn* highlights
state roles, separate constant abstraction, sparse retrieval and expensive
reranking. Exact entire bodies missed all three pairings in the example
family. Updates and the writer recovered different links. Use a union of
independent candidates. Pure structural reranking of the encoder's top
results would miss the strongest writer example. For a live unsolved prompt
include visible neighbors and an independent lookup by current writer
proposals or their prefixes. Re-encode shortlisted prompts and score legal
donor structures in a batch at the same frozen version as proposal generation.
A frozen CLI generation can precompute the full reference. No old embeddings
or scores may be used with new weights. Measure lost recall and synchronization
cost of the live shortlist separately.

**Alternatives.** [RVSDG](https://www.alphaxiv.org/abs/1912.05036) motivates
dependencies across iterations. [Anti-unification and Generalization](https://www.alphaxiv.org/abs/2302.00277)
supports typed shared templates and consistent reuse of holes. Start with
small matching subtrees for explanations and candidate edits. A general graph
IR, equality saturation, automatically invented instructions and global
pair mining add proof and maintenance burdens before there is demonstrated
gain. [Stitch](https://www.alphaxiv.org/abs/2211.16605) optimizes compression.
[IntSeqBERT](https://www.alphaxiv.org/abs/2603.05556) evaluates arithmetic
representations and prediction. Neither establishes donor utility. Compare
BM25 over typed fields and exact overlap before incorporating an external
search engine. Defer approximate nearest neighbors and score pruning unless
the exact version is too costly. Require safe upper bounds for exact top-k,
including ties and changing frequencies. The report's scale extrapolation,
weights, thresholds and quantization are hypotheses. Similarity provides no
license to rewrite or publish a program.

## 6. Change the mix of attempts only under comparable work

**Decision.** Keep cold independent exploration at the existing rate. Test
one independent attempt per twenty model opportunities on mature archives,
one stateful attempt in four eligible edit opportunities and a coordinated
second edit on one in twenty eligible edits, with a smaller three-edit arm.
These are initial experimental levels. Pair with unchanged, intermediate and
maturity-aware controls described in the [study contract](contracts/validation.md).
Keep final edits legal, fit the final child once and record the entire chain.
Compare a simple native fitter in front of the existing fast path and Z3.
Keep the simpler path only on evidence of net benefit. No cutover based solely
on submission rate, number diverted from Z3 or one lucky seed.

**Rationale.** Independent draws contributed breadth and little direct return
in this mature window. Coordinated refinement was feasible on loop parents
but routed nearly all work to the solver. Track effective fits, revisits and
time separately. [Mutation Without Variation](https://www.alphaxiv.org/abs/2606.05408)
provides a reason to measure structural revisits as well as surface changes.
[The program is still there](https://www.alphaxiv.org/abs/2606.13799)
motivates crossing changes that fail separately. [Evolutionary Multi-Task
Optimization](https://www.alphaxiv.org/abs/2605.22613) motivates related
and conflicting transfer controls. These studies use different tasks or
generators. None supplies rates for this learner.

**Alternatives.** Eliminating independent draws violates principle I. A
permanent fixed low rate could starve a cold run. Increasing all edit types at
once would confound allocation with solver pressure. The earlier native fit
pilot reduced downstream work on synthetic cases but changed some valid
assignments. Different solutions are acceptable candidates for comparison.
Revalidate every result against visible constraints and track downstream
verified diversity, repeat work and fallback effects. Preserve the producing
solver, exact assignment and policy for replay. Keep the old implementation in
the comparison revision only after selection.

## 7. Preserve one gate for learning and a separate correction channel

**Decision.** Require current full-source eligibility independently for every
recipient. Retain the increasing loss multiplier `h / (h + 80)` for held-out
matches `h`. Offer every distinct current example through the normal training
pool, without turning each publication into a new optimizer step. Measure
per-entry exposure, effective weighted mass and successful updates. Keep the
existing bounded relative error and complete visible hit mask for edits.
Treat evidence bands as reporting categories only.

**Rationale.** The [existing weighting](../../src/oeis_learn/learning.py)
already gives graded credit. A near-perfect wrong recurrence can otherwise
receive almost full weight. Some programs may qualify for many entries.
Training every duplicate or replay would amplify common prefixes. Compare
entry-balanced sampling against the current policy at equal optimizer work,
tracking the mass contributed by the largest shared families. Revalidate
membership immediately before an update after a withdrawal.

**Alternatives.** Do not feed a fraction of a failed hidden prefix, hidden
failure location, eligibility band or remaining file length into search.
Investigate visible-only correction offline. Positive training on failed or
pending evidence would require a different constitution.

## 8. Prefer proven redundant operations to unsafe algebraic shortcuts

**Decision.** Begin with a backward liveness check plus a dominance proof for
already evaluated, unchanged expressions. Check type, reachability, stable
operands, evaluation order and traps. Test unused local removal, equal arms,
invariant stores, repeated control conversions and literal-rule overlap
separately. Require both bounds of a control conversion and safety of operand
evaluation. Recompute proofs after refitting. Compare actual lowering and fuel
with and without loop-interior literal synthesis. Consider cost-aware suppression
where synthesis increases work per iteration. Do not pick a new global literal
ceiling from the initial rejections.

**Rationale.** Local counterexamples to unrestricted absolute value deletion,
the measured bits available from dominated assignments, and overlapping
literal rewrites are in [the survey](measurements.md). [Cranelift's treatment
of effects](https://github.com/bytecodealliance/rfcs/blob/main/accepted/cranelift-egraph.md)
illustrates why ordered error-producing operations need special care.
Eliminating a declaration can change resource behavior. Minimize the trusted
rule set. A shorter representation or passing the recipient's tests alone is
insufficient for rule validation.

**Alternatives.** Reject unchecked global dead-store removal, automatic
promotion of changed assignments and per-binding proof by sampled indices.
Compare retiring `literal-neutral` to disjoint rule dispatch including
individually disabled rules and old traces. The [follow-up decision](rewrites.md#follow-up-decision-before-convergence)
requires paired checks for changed matches and re-simplification. Full origin
testing on training misses remains opt-in. Check every changed pair on the
comparison panel. Reuse existing failure export and replay. Disable an
implicated rule, restore original bindings, recheck affected results and
restore full comparisons on contrary evidence.

## 9. Evidence needed before adoption

**Decision.** Spend the next measurement effort on exact CPU replay with real
visible inputs, bounded long-program calls, durable restarts and controlled
retrieval. Reopen Rust proposal normalization, retained memory, checkpoint
serialization, caches and worker scheduling with the revised workload. Count
end-to-end savings with dependents. Preserve a transparent negative result.
Use [one protocol](contracts/validation.md) across comparisons.

**Rationale.** These uploads lack all per-program arrivals, all historical
bindings, a complete restore bundle and a pre-exposure model. They cannot
establish capacity at production load, an exact migration loss or unbiased
out-of-time gains. Gather the missing slice from a frozen save or normal
operations only for a decision it can change. Do not silently replace missing
evidence with generation 29 weights or previous trial data.

**Alternatives.** No dedicated HIP command is needed for planning. No long
live allocation grid, forced profile rerun, sampler bake-off or automatic
failure on elapsed time. If CPU tests cannot resolve contention with concurrent
learning or a changed device interface, combine the outstanding questions
in one short resumable replay with a single review archive. Long-horizon yield
belongs to monitored normal use after approval.
