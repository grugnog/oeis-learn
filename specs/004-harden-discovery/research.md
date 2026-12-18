# Phase 0 — Evidence and decisions for Spec 004

[Specification](spec.md) · [Implementation plan](plan.md) · [G52 measurements](#g52-measurements-from-scoping) · [Current results](results.md#current-coverage)

The application baseline is `20e60d20`, the reviewed requirements are `ece111d8`, and
the G52 trainer ran `45ec8bf9`. Keep the later repeated-conversion and pending-work
fixes. This review resolves how to start each study. Only measured results can decide
which optimizations to ship.

## Evidence available before implementation

The following are external inputs to local development. Keep the raw data outside Git.
The repacked summary identifies the exact parts even where an earlier upload used the
same file name. Use the existing receipts as the inventory. Do not rescan the HIP host
to recreate them.

| Artifact | Identity and scope | Use and limitation |
| --- | --- | --- |
| Repacked `00-summary.json` | SHA-256 `ca8d9621824fa9c70c6ba668b4a104158ebc5e9aab89d5519369b72acfd9736c` | Pin rechecked, complete scan, 19 matching archives totalling 461,607,922 bytes. Use the listed SHA-256 for each part. |
| Groups 01 and 02 | 3,774 context records and 1,335 sampled audits | Separate saved windows within one run and setting from the overlapping live log. Use scan counts for prevalence. Failures are oversampled. |
| Group 03 and 15 parts of 04 | 7,029 selected IDs and 3,122,178 full-match events from 12,128,610 audits | Supports listing and token analysis. Omits partials, many original terms, live sampling pools and unselected attempts. |
| Group 05 | `model-00000052.pt`, SHA-256 `22e63ed9c9657ea2c34a8c4fcd6f726ba84dab0ddcb25a15f51028cea6543265` | CPU scoring with model 11,770,606. The optimizer, pending queue and random streams need a full checkpoint. |
| `OEIS-004-evidence-review-v4.zip` | SHA-256 `1156714fa063370e2a9b8e5a9c71ac6b02c2c6ec6f4cf6e006510fd57e61463e` | The nested `OEIS-004-sample-history.zip` contains the canonical records and audit map. Includes digest-verified reconstructions. Analysis only. |
| G52 guest | SHA-256 `dde6818c7583bf75e0508c6c43327c37e98da1b1f8d1acf80db34d9ede6cadc6` | Locked Rust 1.100.1 build with the Cargo path remapped to `/opt/cargo`. ABI `oeis.big.v1`, 10,000,000 fuel, 64 MiB. |

The [quickstart](quickstart.md) gives the checks. In planning, all 19 part hashes
matched. The compact file passed the safe loader, publication identity and weight digest
checks. The 1,327 referenced events resolve to 1,266 distinct SHA-256 keys, including
five recovered through earlier history. Eight interruptions have no key. A default local
guest build produced a different hash because dependency paths appear in the binary.
The single Cargo path remap reproduced the historical bytes. Regenerating both bound
programs from source and replaying each recorded first difference with that guest
reproduced all 574 rejections. This check covers one input per event.

**Evidence still needed for later decisions.** Authenticated source pairs are necessary
for independent qualification and complete score coverage. A full saved state and
reachable history are necessary for a release rebuild. Real save stalls, cold and warm
recovery, device throughput and peak allocated storage belong in the combined workstation
validation. The second checkpoint, exposure records and unused suffixes affect only
learning or predictive claims. No HIP request is necessary for planning.

## Decisions and alternatives

### 1. Keep one correctness path and separate the two checks

**Decision.** Extend [the Rust simplifier](../../crates/oeis-core/src/simplify/mod.rs)
and [rewrite.review](../../src/oeis_learn/rewrite.py), shared by live admission and
requalification. Replay the old pair first. Then regenerate from the original with
the proposed rules and compare under the same limits. Qualify the selected program
against the catalog separately. Preserve the old trace, slot map and both outcomes.

**Rationale.** The 114 G1 and 460 later rejections reduce to 494 distinct bound pairs
across 277 IDs. Of 574 recorded differences, 571 lost a returned integer and three
turned exhaustion into an invalid operation. Extra fuel resolves those single-index
differences but changes the question. Removing `commute` still left 168 failures,
including 47 with compaction alone. Even deleting a local changes guest initialization.

**Alternative considered.** Blanket suppression of reordering leaves other failures
exposed. Retain per-rule switches. Extend backward liveness through both loop edges
until stable, preserve counter reset and bound evaluation, and intersect proven
defaults at joins. Check eager `select`, lazy branches and literal loading costs.
Test a literal control 0/1 fold separately. Its pilot saved 2.85% under proxy weights,
versus 0.179% for default substitution and 0.005% for empty branches. These three
comparisons shared a baseline and cannot establish two consecutive low-gain rounds.

### 2. Optimize full comparisons before considering a lower rate

**Decision.** Measure cold work, hits and remaining misses. Start with exact result
reuse and bounded native sharing between comparison and qualification. Run lower
rates only as isolated offline experiments. Keep production at 100%.

**Rationale.** G34–52 had 1,320,256 misses in 2,949,978 comparison lookups. Call
counts cannot price the misses. A simulated 10% threshold without known-case overrides
missed both eligible A000004 fallbacks. Repeating the same missed context gives no
independent chance of detection.

**Alternative considered.** Random per-index checks weaken a selected comparison,
consume randomness and can hide late failures. Sample whole contexts only in the
experiment. Require exact prior verdicts, mandatory classes, isolated caches and the
[constitution's explicit authorization](../../.specify/memory/constitution.md#evidence-for-a-simplified-program)
before any later live exception.

### 3. Separate an original's disposition from its retry state

**Decision.** Keep the [rebuild journal](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/src/oeis_learn/rebuild.py). Replace
the blanket retry on every inconclusive comparison with a reason recorded alongside
the selected original. Require both exact resource outcomes at the same input to
settle deterministic exhaustion. Keep worker interruption retryable. Only complete
independent qualification can settle an input.

**Rationale.** The G105 conversion had 11,687 retryable comparisons and zero unresolved
originals. The sampled dual exhaustions justify a new distinction. Leave older flags
untouched unless the underlying evidence warrants a new decision.

**Alternative considered.** Treating all inconclusive records as terminal loses repairable
work. Retrying all of them with unchanged limits wastes executions. Treating all retries
as blockers would reject a valid independently checked fallback.

### 4. Reconcile a moving source without advancing the learner

**Decision.** Use one pinned, WAL-aware backup and a verified bundle for bulk work.
Keep a compact destination, a resumable per-origin ledger and the existing sealed
history. Follow later completed generations explicitly. Perform final reconciliation
under the writer lock after a clean stop. Build the candidate from the last saved
bundle without running the scheduler. Prove equivalence on the advancing fixture.

**Rationale.** [Existing resume tests](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/tests/test_requalification.py) correctly
keep the original pin. A separate explicit advance is essential. Bundle rotation deletes
the file two saves back. Open the selected bundle while selecting the SQLite snapshot
and verify the held bytes. The existing forensic writer can collect worker replies,
rebuild parents and clamp pending training draws. The old conversion drops novelty
state. Those behaviors cannot preserve an advancing learner exactly.

**Alternative considered.** Repeating the whole export, forensic archive and clean
conversion on every rule change duplicates evidence and leaves a large final pause.
Retain verified histories by reference and stream compact results. Never rely solely
on old rewrite traces to identify affected originals. Test remounts and dependency
loss before switching.

### 5. Make routine startup proportional to the training evidence it consumes

**Decision.** First time and remove repeated joins, decoding and serialization.
Verify each interned value once per consistent read. If routine startup still misses
the target, trial a compact ordered training view sealed by the generation bundle.
Use the exhaustive path for bootstrap, integrity fallback and the comparison oracle.

**Rationale.** One 1,626-second startup spent 321 seconds on selection, 173 on search
restore and 1,130 on archive activation. Removing the three largest activation costs
would still leave roughly 601 seconds. [Archive.select and activate_compact](../../src/oeis_learn/state.py)
inspect overlapping data. Later eligible admissions can replace the preferred binding
without changing the first discovery marker. Loading marked rows alone can silently
alter training. The observed 188–208 second progress gaps leave save duration unknown.

**Alternative considered.** Trusting dates or skipping digest checks fails the
unchanged-date corruption test. A validated view must protect its own bytes, preserve
sampling order and authenticate archive data on later use. Reject the extra view if
its maintenance erases the measured benefit.

### 6. Separate durable evidence from replaceable tests

**Decision.** Keep transactional state and provenance in SQLite. Measure two inventory
snapshots. Compare smaller indexes, compression and byte-bounded eviction of writable
test results first. Evaluate DuckDB over Parquet only as an optional analytical reader
of a fixed export, outside the trainer dependency set.

**Rationale.** The 84.45 GB writable test cache accounted for 83.7% of the observed
100.92 GB history directory. A lossless sample compressed well, but neither growth nor
the effect on misses and throughput follows from this snapshot. The 362 GB clean peak
and 862 GB workspace with experimental copies have different boundaries.

**Alternative considered.** Moving live writes to a column store adds migration and
concurrency risks before a point-lookup or recovery benefit has been shown. Deleting
a sealed archive's test file would also invalidate its existing receipt. Separate
optional caches prospectively.

### 7. Share results within a worker before changing worker counts

**Decision.** Try a bounded worker-local cache of exact indexed outcomes. Keep the
current job policy. Use [Handoffs](../../src/oeis_learn/handoffs.py) for waiting,
service and busy time. After measuring duplication compare fixed splits under the
same workload. The original conditional simulation produced no usable windows on
HIP. The startup follow-up measures whether automatic selection can preserve settled
throughput and avoid retuning after code changes.

**Rationale.** Mean cross-admission depth was 7.91 of eight, assigned work 6.04
and visible depth 54.03. These snapshots combine running and waiting work. Busy
worker-seconds and delays distinguish contention from a long tail. The current worker
can dispatch a single recipient when ordinary work waits, limiting opportunities
inside one batch.

**Alternative considered.** A global result service adds contention and another failure
mode. If local sharing lacks useful overlap, measure a bounded group of already eligible
recipients with the existing scheduler. Drop the optimization if direct wait, coverage
or end-to-end throughput fails its comparison.

### 8. Preserve the evidence boundary in reports and model studies

**Decision.** Keep the [unenriched listing](../../src/oeis_learn/listing.py) path.
Join metadata and magnitude to the same witnessed audit, then reduce and rank.
Use the reversible fixed vocabulary code from the pilot with explicit decoding tests.
Use fixed-weight CPU studies with fresh encoder caches and identical fitting inputs.

**Rationale.** Only 140 long-qualified IDs have aligned magnitudes in the extract.
Revealing their suffixes again would measure selection. The [previous evaluation](../002-improve-discovery-yield/workstation-review.md#what-the-weights-learned)
found 95.32% teacher-forced token accuracy on acquired examples and zero solutions
on the fresh panel. Both [Learner](../../src/oeis_learn/learning.py) feature and
memory caches can conflate different masks or prefixes of one ID.

**Alternative considered.** A magnitude ranking alone rewards growth. Require
constant, affine and difference controls and genuinely withheld outcomes for claims.
Keep ablations separate from retraining. Report exposure gaps instead of assuming
unseen families.

### 9. Consolidate host work and release by evidence

**Decision.** Extend the [existing workstation handoff](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/scripts/validate_requalification_hip.py)
with a separate validation mode. Prepare inputs, run compatible checks on disposable
copies, repeat timings and package a single bounded summary unattended. Keep the
live switch a distinct authorized operation. Use the measurement and release rules
in the plan for decisions.

**Rationale.** One operator handles each command and upload. Existing stage receipts,
image checks and the CPU handoff shim cover much of the work. Earlier apparent
packing gains failed [repeat measurement](../002-improve-discovery-yield/workstation-performance-review.md).
A single aggregate speed or an unclassified pause is insufficient.

**Alternative considered.** Separate uploads per study and a new experiment service
both introduce avoidable overhead. An unavailable second checkpoint leaves the
adaptation comparison open. It does not prevent shipping an independently verified
recovery improvement.

## G52 measurements from scoping

The following observations come from the repacked export, the v4 scoping
and lineage review, the long-match pilot and the earlier-history return.
They predate the implementation experiments. In particular, the historical
normalizer was v3 at 10M fuel. The [later guarded tests](results.md#t019t021--full-comparison-and-independent-qualification)
and [27-switch comparison](program-review.md) used different policies.

### Scan versus replay

| Historical events | Identical | Agreement | Improvement | Inconclusive | Rejected | Interrupted |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G1 conversion, 3,154,898 | 273,948 | 2,863,465 | 5,684 | 11,687 | 114 | 0 |
| G2–52 live, 8,973,712 | 2,337,789 | 6,574,438 | 19,170 | 41,847 | 460 | 8 |

The 1,335-event sample deliberately included every rejection. The
converted archive accounted for 586 events, digest-verified CPU
reconstruction covered 589 events from 556 distinct records, live lookup
supplied 147 and earlier history five. The eight G31 worker interruptions
had no reference. Reconstruction matched the archived records for all 586
control events. The first live lookup timed out after 120 s. A longer
retry returned 147 of 152 keys after 226 lock retries over 463.5 s.
The earlier-history ZIP identified the five missing records by digest,
leaving their exact directory unspecified. With a temporary SQLite copy
the saved earlier path resolved all five. Omitting that root reported
missing history and corrupting a record caused a digest failure.

The last 152 events were 88 agreements across 80 IDs and 64 improvements
across 58 IDs. Three in each group qualified. The writer targets shrank
from 1,782 to 1,213 tokens and from 2,173 to 1,411 respectively. The
agreements covered 230,328 positions. The improvements recorded 157,199
recoveries in 614,095 positions. CPU replay checked all 88 agreement
windows and seven improvement windows, including the three eligible ones.
For the other 57 it checked 456 selected indices. That is 291,790 tested
positions in total. At least one recovery reproduced for every improvement.

| Earlier record | G | Tokens | Compared | Recovered | Saved qualification |
| --- | ---: | ---: | ---: | ---: | --- |
| A000982 | 3 | 35 → 29 | 3,001 | 0 | Eligible representative |
| A355816 | 3 | 34 → 28 | 10,001 | 1,811 | Mismatch after 20 |
| A053229 | 4 | 32 → 26 | 10,000 | 3,847 | Mismatch after 52 |
| A243834 | 4 | 23 → 10 | 10,001 | 4,020 | Mismatch after 44 |
| A354995 | 5 | 39 → 10 | 10,001 | 5,269 | Mismatch after 29 |

These five cross-target model proposals are included in the 152 above.
The four with 14,947 recovered values all failed OEIS qualification.
A000982 removed a multiplication by zero and addition of zero. Both
versions agreed with ⌈n²/2⌉ for n from 0 through 3,000. The extract
supplied 120 catalog terms. Later admissions at G23, G35 and G41 have
their own audit identities.

### Rule isolation and sampling

In G1, `commute` appeared in 112 rejection traces and reproduced 110 losses
by itself. Disabling it left four G1 rejections and 164 later ones. Of
those 168, 47 had only `compact` and nine only `add-zero` in their traces.
At the same 574 first differences, changing only the diagnostic limit
to 20M on both sides yielded 571 equal integers and three equal invalid
operations. This preserves all recorded 10M rejections.

An initial retrospective simulation took a fixed SHA-256 threshold over
policy, rule list, input and executable identities. There were 110 distinct
contexts among the 114 G1 losses and 529 across all 574. Without overrides,
the numbers below count **events detected**. The [later rate study](results.md#t025t029--successive-rounds-indexed-execution-and-coverage)
counts **misses** after expanding mandatory checks on implicated rules.
Their different 25% results follow from the different selection policies.

| Rate | G1 detected / 114 | Eligible A000004 detected / 2 | Combined detected / 574 |
| ---: | ---: | ---: | ---: |
| 10% | 7 | 0 | 47 |
| 25% | 23 | 1 | 138 |
| 50% | 54 | 2 | 282 |
| 100% | 114 | 2 | 574 |

### Early simplification probes

Three independent changes ran on 775,367 representatives with two fallbacks
kept unchanged. Structure hashes split the rows into 620,594 and 154,773.
IDs can occur in both. Counts include the end token and weight IDs equally,
then representatives within each ID. The live stateful sampling pool was
unavailable. These estimates precede regrouping and independent qualification.

| Candidate | Rows touched | First split saving | Reserved saving | Overall saving |
| --- | ---: | ---: | ---: | ---: |
| Convert control zero or one to an integer literal | 380,352 | 2.85% | 3.03% | 2.85% |
| Substitute defaults for unwritten locals outside counters | 35,614 | 0.176% | 0.219% | 0.179% |
| Drop empty branches with restricted conditions | 4,639 | 0.005% | 0.007% | 0.005% |

On A080861 folding one exposed a redundant multiplication and preserved
three bindings. [Literal loading cost](results.md#loading-cost-of-control-literals)
explains the separate fuel risk. In 240 legal draws with budget 48 and
seeds 4000–4239, 777 individual-rule and 221 combined changes agreed on
seven signed and boundary probes. Repeated normalization was stable.
Another 52 literal folds agreed. On 266 selected real variants (90 folds,
90 default substitutions and 86 empty branches), six had complete supplied
index lists. All 3,185 positions for those six matched the supplied values.

### Throughput and queue observations

These windows overlap. Active time uses the historical trial clock, which
can include save stalls. The end of the live sample reached 5,115 IDs,
29 beyond the saved G52 endpoint.

| Window | Proposals | Updates | Active s | Added IDs | Proposals/s | IDs/million | IDs/active h |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| G6–28, eight checkers | 54,120,745 | 576,595 | 79,136.0 | 714 | 684 | 13.19 | 32.5 |
| G34–52, twelve checkers | 66,490,692 | 702,911 | 67,223.8 | 706 | 989 | 10.62 | 37.8 |
| G49–52, twelve checkers | 10,749,641 | 113,695 | 11,356.5 | 117 | 947 | 10.88 | 37.1 |
| Live tail, twelve checkers | 11,450,440 | 121,094 | 12,134.9 | 133 | 944 | 11.62 | 39.5 |

Across individual saved intervals after G34 the rate ranged from 7.45 to
15.11 IDs per million. Of 696 first IDs reaching at least 100 matches in
G34–52, 229 came from the model, 414 from edits and 53 from transfer. The
ten short solves lacked that breakdown. Live additions were 41 model, 83
edit and nine transfer, with 115 direct and 18 cross-target admissions.

The 2,229 live samples included 560,574 completed cross checks, 51,402,709
capacity skips, 5,228 pending skips and 75,682 fan-out skips, with repeats.
The trainer deferred proposals for 2,928 s. There were 256 solver wall
timeouts, zero worker losses and zero handler errors. Mean solver assignment
was 3.07. [Sampled queue depth](#7-share-results-within-a-worker-before-changing-worker-counts)
includes assigned work. Neither the skips nor the different historical rates
establish a better worker allocation.

### Storage and startup before the changes

Selected file sizes at G52 were 26.83 GB active, 100.92 GB in writable
history and 352.76 GB retained from conversion. The writable test cache
used 84.45 GB (83.7% of writable history). The converted qualified store
included another 110.28 GB of tests. The [conversion receipt](../003-requalify-discoveries/tasks.md#t136-workstation-acceptance-for-generation-105)
recorded 18,554 s including 2,743 s for recovery. Its 362.17 GB peak
included 9.41 GB active and the retained 352.76 GB. The separate 862 GB
workspace included experiments. These overlapping footprints cannot be
added to estimate migration headroom.

In 96 keyspace probes, low-level zlib compressed 58 comparison payloads
from 811,934 to 269,678 bytes and 30 qualification payloads from 88,997
to 36,996 bytes. The [later on-disk trial](workstation-results.md#storage)
included page and index costs and found much smaller relative savings.

G34–52 reports repeated **one** 1,626.1 s startup. Selection took 321.3 s,
search restoration 173.4 s and activation 1,130.0 s. Activation included
473.5 s checking digests, 399.0 s reading SQLite and 152.2 s decoding JSON.
Index checks already reused 8,056,146 walks. The three progress gaps
around saves were 198.7, 208.4 and 188.2 s against a typical five seconds.
Actual save and pause spans first became available in later trials.

### Listing and ranking pilot

Of the 3,122,178 full-match events, 1,343,539 lacked an eligible tier.
Grouping by structure, ordered binding and execution rule yielded
1,344,579 distinct bound programs and 1,401,202 ID and program pairs.
Of the latter, 776,857 qualified, 710,279 qualified in the longest tier,
279,534 carried a prediction and 143,670 met both the long and prediction
conditions. Filter each audit before grouping so that all conditions apply
to the same evidence.

Among 3,781 long-qualified IDs, 3,707 carried `easy`, 61 had known
keywords without it and 13 were unknown. The pilot ranked the 140 with
aligned magnitude from 18,682 ID and program pairs. The score divides
the sum of log₂(|value| + 2) by the reversible program cost in bits.
For each ID the lowest-cost program won, with ties broken by program ID.

| ID | Terms | Program bits | Magnitude / program bits |
| --- | ---: | ---: | ---: |
| A004972 | 1,001 | 102 | 199.34 |
| A005491 | 1,001 | 82 | 312.14 |
| A087323 | 3,001 | 154 | 29,427.56 |

Rapid growth dominates the top rank. For the short A004947 example,
encoding the affine coefficients alone cost 20 bits. The [later control](results.md#study-10--length-and-controls)
cost 86 bits after including model selection and residuals. Neither test
predicts beyond the 34 supplied terms.

## Maintenance follow-up

### Does simplification erase random work?

**Decision.** Investigate independent draws first. Keep the current generator and
edit mix during measurement. A program must return a value. A simple return can
solve a sequence or supply a parameter to fit, so it is a warning sign alone.

**Local evidence.** At `402bca6c` the CPU extension built at `0a91af56` had
unchanged Rust sources. Use Python `random.Random` with seeds 215, 216 and 217,
restarting each stream for each arm. Normalize unbound structures with all 27
rules explicitly enabled. This measures the effect on syntax before fitting.

| Work | Count | Interpretation |
| --- | ---: | --- |
| Independent draws | 30,000 | 10,000 per seed using `Run.budget` and a 64-bit seed per `_native.draws` input |
| Already just a literal, index or parameter return | 3,774 | No simplification needed |
| Reduced to that form solely by dropping declarations | 7,033 | No executable computation removed |
| Other draws reduced to that form | 14,491 (48.30%) | Includes dead statements. In 4,224 draws a compound return expression itself became a leaf |
| Distinct raw → normalized structures across draws | 16,997 → 2,790 | 7,556 outputs returned literal zero, up from 925 raw, with 3,964 distinct raw inputs mapping to it |
| Expression mutation attempts | 15,258 | 1,013 already identical to parent, zero invalid |
| Changed children returning to the normalized parent | 346 / 14,245 (2.43%) | 116 had `add-zero` in the child's trace. Per-seed counts were 116/4,747, 127/4,764 and 103/4,734 |

For mutations, take the shortest token sequence per entry among qualified rows
flagged representative in the 15 G52 program parts, breaking ties by audit ID.
In sorted entry order call `_native.edits` once per seed on all 5,086 structures,
20 positions, a fresh 64-bit seed each, refit disabled. One actual child changed
`1 + index × p0` to `1 + (index + 0) × p0`. Only `add-zero` fired and the
original structure returned. This selected panel omits ordinary near misses,
stateful edits and refits. It cannot estimate the live mixture.

**Alternatives considered.** Counting every rewritten draw (25,851/30,000)
conflates shortening with erasure. The existing `novelty.py` repeat counter
uses a bounded independent-draw history and a narrower key. Global concentration
also pools different requests. Measure incremental repeats in comparable fitting
opportunities and check bindings, outcomes and cost before considering redraws.

### Rebuild scope and resource targets

**Decision.** Use the verified current winner for every entry and template as
the input to a stopped, read-only conversion. Warm-start a finite training block
from the existing optimizer and model. Re-lower both sides at 16M fuel.
`rewrite._review` inherits the input limit, so changing the default alone
would leave older comparisons at their recorded budget.

**Rationale and alternatives.** The historical exhaustive path follows predecessor
originals. It would reintroduce excluded candidates and more work. A single program
per ID would lose other eligible templates. G105's 3,154,898 originals and 617,985
representatives illustrate scale only. The earlier 362 GB conversion peak and
862 GB deleted workspace overlap. Price the new installation from its own pinned
counts, including preservation of evidence. Avoid a second source copy while
keeping a usable rollback. Restarting the model discards learning, and immediate
discovery would confound the effects of changed targets with new data.

### Retiring old state

**Decision.** Preserve model generations for offline evaluation and keep only one
active database after acceptance. Record the last compatible Git revision for
reading retired formats.

**Rationale and alternatives.** `state.py` can proceed after a compact export
failure and rotates old full bundles. A filename inventory alone cannot guarantee
that a generation will still load. Some conversion directories also supply history
through `compact.locate_history`. Verify independent scoring and replay before
removal. Retaining whole past installations would duplicate large caches and
maintaining every reader would enlarge the supported recovery surface.
