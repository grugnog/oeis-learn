# Study 2 extension · Which writer programs can we shorten?

CPU investigation, 14 December 2026, on `004-harden-discovery` at `17edaf2a`.
[Commands and isolated sources](experiments/simplifier/README.md) ·
[All 43 combinations](experiments/simplifier/matrix.csv) ·
[Proposed work](tasks.md#phase-12--shorter-writer-programs-us1)

**Keep the 12 v4 defaults and full comparison.** Prioritize guarded Rust changes.
The largest combination shortened held-back full-match draws by **18.27%**
and held-back original draws by **6.03%**. It also introduced **16 new
rejections** at historical failure indices relative to v4. Direct egg integration
contributed **zero** further tokens after bounded term matching. These are CPU
estimates of target length. They say nothing yet about learning or discovery rates.

## What was measured

The question is whether two writers of the same mathematics become easier to
recognize as the same program. Preserve the state and update of a recurrence.
Count the complete legal writer target including EOS. Charge repeated reads,
parameter ordinals, declarations, sets and gets. Reject memorized fits, loop
unrolling, duplicated branches and short encodings of sample-specific cases.
Timing constrains feasibility. A fuel or memory change can invalidate a proposal.

### Baseline and inputs

- Reviewed the constitution, FR-010–013, SC-001–002, T022–025 and
  [T112](results.md#t112--cost-before-rewrite-selection), including the guard
  registry, parser, grammar, lowering, live review and offline round scorer.
  `typed-rewrite/v4` already folds known comparisons and lazy branches, respects
  eager selection, removes guarded zero/one arithmetic and simple cancellations,
  orders total commutative operands outside loops, removes proven inverse casts,
  prunes dead and identity stores and dead loops, and compacts loop-free locals.
  A loop retains its layout and operand order because both can move fuel boundaries.
  Native `loop-liveness`, `empty-branch`, `empty-loop`, `typed-default` and
  `control-literal` remain independent opt-ins.
- Rechecked the quickstart's 19 parts, v4 review and compact model against
  summary `ca8d9621824fa9c70c6ba668b4a104158ebc5e9aab89d5519369b72acfd9736c`.
  Run `07e09abfbd8a4aa0ad6df4ef88d59a11`. Generation 52,
  model 11770606, source `45ec8bf9c5835defeb6cf5ae3cc2999736ffa7d8`,
  catalog `57bbd254e161585873f56950ff19ba6dc4aeb66c`. Guest SHA-256
  `dde6818c7583bf75e0508c6c43327c37e98da1b1f8d1acf80db34d9ede6cadc6`,
  ABI `oeis.big.v1`, 10,000,000 fuel, 67,108,864 bytes. Binding recovery and
  frozen lowering must reproduce the archived original package exactly.
- Reran `inventory`, `replay` and the two-origin `round` with seed 4052.
  The 1,327 events reference 1,266 verified records. Eight interruptions lack
  history. First-difference replay reproduced 574 rejections across 494 pairs
  and 277 IDs, 571 lost integers to fuel and three fuel-to-invalid changes.
  Another 256 events had shared fuel exhaustion. The A000004 controls again gave
  1,024 tokens on evaluation for all five switches and 6,912 → 2,816 for loop
  liveness on the other origin. No switch was retained. Those controls remain
  regression tests, with their original split confined to that control run.
- The 15 full-match files contain 3,122,178 records. Their starting point is
  the exported structure and binding. Earlier unsimplified source is generally
  unavailable for these records. The `typed-rewrite/v3` history population starts at the original
  bound source, including programs that previously failed. Never pool the two
  populations to estimate training gains.

### Frozen design

Use seed **405212**. Exclude all audited IDs from the full-match draw.
Stratify by first matching form (loop, statement if, select, other), presence of
parameters and archived representative status. Keep the lowest 400 SHA-256
ranks of `405212/sample/<audit>` per cell, including all 87 fitted if
representatives. Add up to eight qualified representatives per authenticated
ID by the same rank and deduplicate. Together with all history events this
yields 7,660 rows. The exported sample deliberately overrepresents rare forms.

Join each canonical input to its default normalized form, transitively across
origins and bindings. Hash `405212/group/<lexicographically least source>`
modulo ten, placing 0–5 in exploration, 6–8 in holdout and 9 in reserve.
Force old A000004 original components into exploration. The resulting 6,229
components split 3,685 / 1,926 / 618. No raw or v4 structure crosses a split.
IDs may recur. The split tests unseen structures. It cannot establish transfer to new sequences.
Manifest SHA-256 `ca6112e19ab29c54b74084e30c6c65fb1b9a8de77e5ff4e4902052ef18ea0de8`.

| Screen | Rows | Loop / if / select / other | Fitted / repeated slot | Tokens min / median / max | ≥50 tokens | Old rejections |
|---|---:|---|---|---|---:|---:|
| Explore originals | 817 | 584 / 8 / 116 / 109 | 129 / 12 | 4 / 31 / 86 | 95 | 328 |
| Explore full | 3,828 | 979 / 766 / 985 / 1,098 | 1,792 / 97 | 4 / 18 / 117 | 209 | 0 |
| Hold originals | 408 | 327 / 3 / 55 / 23 | 59 / 7 | 6 / 32 / 81 | 33 | 188 |
| Hold full | 1,896 | 523 / 402 / 516 / 455 | 900 / 47 | 5 / 18 / 111 | 88 | 0 |

Choose candidates on exploration only. In particular, add bounded term matching
after inspecting egg's extra wins. Freeze [the list](experiments/simplifier/frozen-arms.txt)
(SHA-256 `1b2b129d1b4057de5e8d844b8a32ed1489ac63af5115edac564ef136c833b765`)
before opening the held-back results. The 102 original and 609 full-match
reserve rows received no candidate scoring. Historical replay of the supplied
failures predates this split. Future adoption needs a fresh prospective panel
if previous diagnostics informed a rule.

### Three different levels of evidence

1. **Structure only.** On 6,949 rows, run all 43 arms. Use native normalization
   and re-encode actual writer tokens after each proposed pass. Compose slot
   maps, require exact bit decoding and binding reconstruction, repeat the
   proposal and trace, and check normalization again. A new direct pass must
   strictly reduce the legal target. Preserve native opt-in expansions for
   diagnosis. No unstable result occurred. A budget stop restores the
   default or the preceding staged candidate. Count the stop even on a tie.
   The broad panel has no catalog or execution claim.
2. **Historical boundary only.** For each of 485 exploration and 269 held-back
   rejection or dual-exhaustion events, compare changed proposals on the single
   archived first-difference index. Give these probes no qualification or
   savings credit. Always retain rejected originals. The existing replay
   accounts for all historical failures, including those outside these splits.
3. **Authenticated execution.** Reconstruct b-files from `03-catalog` using
   `encoder_panel.recover_catalog`, requiring the source hash from the archived
   qualification and the pinned revision. This succeeded for 53 of 561 audited
   IDs. Take all such originals and up to six ranked full-match rows per ID per
   split, excluding loop inputs with more than 1,001 published positions for
   CPU cost. Never truncate a selected window. This leaves **457 events across
   47 IDs**, including just 24 loop rows. All 410 full-match prefix index
   digests matched. Of 47 originals, 36 had additional ordered input metadata,
   all matching. The other 11 rely on authenticated source bytes and the
   current reconstruction. No selected window required supplements.

For every changed executable in (3), use the exact guest and limits, compare
from the original over the complete ordered window to the contract stop, then
qualify the selected executable independently from its first index. Rejection
or inconclusive evidence selects the original. Memoize only identical proposals
within that same audit, source, execution context and process. The 1,080
distinct audit/proposal cases included 422 identical executables and **658
changed pairs, all compared**. Of these, 655 agreed, two recovered values and
one was inconclusive. All 657 successes reached the end. The shared exhaustion
stopped after 557 of 1,001 comparisons. No catalog-panel rejection occurred.
The run issued 3,663,814 comparison positions and 6,178,570 qualification
positions counting separate cursors. Reuse can avoid actual calls.

After fallback use `round_tokens` with native EOS targets and qualification
preference by matched prefix, length and binding. Regroup by entry and writer
structure. No observed draw ordinals or stateful sampling receipts were
available. Use a **proxy** of 4,096 `Archive.sample_examples` draws per
origin and split on common eligible IDs, sorted entries and structures, one
draw per seed `405212 + i`. This keeps the entry schedule paired when a pool
changes. No inferred stateful boost. Report all eligibility changes outside
that intersection. Also compute the exact uniform-entry, uniform-representative
expectation. The old 256-draw round is a separate control.

## Algorithm experiments

### Binaryen

Read the [wasm-opt Rust wrapper](https://docs.rs/wasm-opt/0.133.0/wasm_opt/)
from the 0.133.0 crate and the [Binaryen version 120 pass sources](https://github.com/WebAssembly/binaryen/tree/version_120/src/passes).
Used the CLI version 120, one core, independent fresh input copies, comparing
each pass with the same pass-free re-emission. Sampled the first ten exploration
ranks per origin and shape, with eight available in one cell. Each of the 78
programs was lowered before and after v4 with its corresponding assignment.

| Single pass | Changed raw / v4 | Fewer LocalSet raw / v4 | Fewer If raw / v4 | Median ms v4 |
|---|---:|---:|---:|---:|
| dce | 0 / 0 | 0 / 0 | 0 / 0 | 8.86 |
| vacuum | 18 / 11 | 2 / 0 | 6 / 0 | 8.82 |
| simplify-locals | 30 / 15 | 29 / 13 | 0 / 0 | 9.07 |
| rse | 38 / 31 | 38 / 31 | 0 / 0 | 9.12 |
| coalesce-locals | 54 / 39 | 34 / 30 | 0 / 0 | 8.99 |
| precompute-propagate | 53 / 40 | 2 / 0 | 12 / 5 | 9.35 |
| code-folding | 21 / 15 | 0 / 0 | 17 / 11 | 9.00 |
| local-cse | 1 / 1 | 0 / 0 | 0 / 0 | 8.99 |
| reorder-locals | 44 / 30 | 0 / 0 | 0 / 0 | 8.79 |

`SimplifyLocals` tracks pending definitions and invalidates them across writes
and splits. Test adjacent single-use sinking and simpler leaf propagation.
`RedundantSetElimination` tracks known values including initialization. Test
typed default sets separately from read substitution. `Precompute` suggests
intersecting incoming constants and proving comparisons. `CodeFolding` suggests
identical trailing stores. `LocalCSE` needs a usable temporary and invalidation.
`CoalesceLocals` uses live interference. Module-level initializers, import calls,
control lowering and local numbering account for some changes that do not exist
in writer source. Bigint operations call the guest and literal data live outside
the module. No pass output entered the executable validator, learner or comparison. Reject
a Binaryen round trip, local reordering and generic coalescing for this phase.

### Equality saturation and a smaller alternative

[The Rust probe](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/experiments/simplifier/src/equal.rs) uses [egg 0.11.0](https://docs.rs/egg/0.11.0/egg/).
Start a separate single-sort bigint graph at each admitted expression. The typed
parser and totality check reject potential control errors before insertion.
Opaque reads have expression-local identities. Slots keep their own ordinals
even under equal bindings. Only arithmetic and a guarded bigint/control
round trip enter the graph. Class analysis intersects proven intervals. A
conditional conversion rule requires `0 ≤ x ≤ 2³¹−1`. Unknown facts prove
nothing. Try commutation, association, identities, cancellation and factoring.
No equivalence comes from example outputs.

Each Rust request allows 48 graphs, six iterations per graph, a 192-node
runner limit and 100 ms shared across its graphs. Limits are cooperative at
egg batch boundaries. Discard overshoots and incomplete saturation. At most
12 strictly shortening outer attempts per stage. Extraction charges tree
occurrences, estimates local and slot ordinals and charges two cast operations.
The native whole-program encoder decides after remapping slots. There is no
free graph sharing. A forced node limit of one returned v4 on repeated runs.
Scheduling near a wall limit remains a replay risk.

[The direct probe](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/experiments/simplifier/src/main.rs) instead looks for equal
total terms and factors. `terms` examines at most eight additive operands,
reassociating only to remove a matched pair. This reproduced the observed
multi-step wins after simpler rules. Neither approach crosses a mutable
definition. A generated nested difference took 14 v4 tokens and eight with
either approach, retaining slots [1, 2]. A loop update went from 23 to 19
while retaining the loop and carried subtraction.

A separate exploration-only [sharing check](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/experiments/simplifier/sharing.py)
examined 1,121 parameter-free programs with just a return. All 27 repeated
pure integer arithmetic sites grew with a declared temporary, 26 by four
tokens and one by three. Synthetic explicit sharing cost 14 versus 10
tokens for two small products and 22 versus 26 for a longer repeated tree.
Defer explicit common subexpression elimination unless real marginal savings
survive declaration, store, reads and interference checks.

## Results and decisions

Each row except combinations starts from the same v4 default. The first
numeric column counts shorter **unverified** proposals on exploration /
holdout. The next four columns are **post-fallback proxy tokens** at 4,096
draws each. O means verified originals and F means verified full-match starts.
The final column counts new rejections at the historical first index versus
v4 on those same events. A zero there is insufficient evidence of safety.

| Arm | Screen wins E / H | E O | E F | H O | H F | New rejects E / H |
|---|---:|---:|---:|---:|---:|---:|
| 1 · v4 | 0 / 0 | 66,889 | 80,663 | 73,624 | 79,027 | 0 / 0 |
| 2 · loop-liveness | 252 / 157 | 66,889 | 80,663 | 73,624 | 79,027 | 0 / 0 |
| 3 · empty-branch | 610 / 323 | 66,889 | 80,663 | 73,624 | 78,404 | 0 / 0 |
| 4 · empty-loop | 357 / 178 | 66,889 | 80,525 | 73,317 | 79,002 | 0 / 0 |
| 5 · typed-default | 692 / 417 | 65,430 | 78,750 | 73,624 | 75,260 | 2 / 1 |
| 6 · control-literal | 1,655 / 829 | 60,760 | 75,052 | 69,488 | 73,496 | 5 / 7 |
| 7 · all five | 2,696 / 1,424 | 59,560 | 72,876 | 69,181 | 70,281 | 6 / 6 |
| 8 · ctrl | 886 / 496 | 65,524 | 77,937 | 73,624 | 75,941 | 0 / 2 |
| 9 · range | 632 / 335 | 63,985 | 76,997 | 73,624 | 74,380 | 1 / 2 |
| 10 · rse | 140 / 69 | 66,889 | 80,498 | 73,624 | 78,991 | 4 / 6 |
| 11 · copy | 185 / 86 | 66,889 | 80,421 | 73,624 | 78,843 | 0 / 0 |
| 12 · sink | 18 / 6 | 66,889 | 80,621 | 73,624 | 79,027 | 0 / 0 |
| 13 · tail | 0 / 0 | 66,889 | 80,663 | 73,624 | 79,027 | 0 / 0 |
| 14 · extra cancellation | 78 / 39 | 66,889 | 80,152 | 73,624 | 78,581 | 1 / 0 |
| 15 · factor | 20 / 11 | 66,889 | 80,579 | 73,624 | 78,787 | 0 / 0 |
| 33 · bounded terms | 144 / 77 | 66,196 | 79,871 | 73,624 | 78,434 | 0 / 0 |
| 26 · egg alone | 135 / 67 | 66,196 | 79,767 | 73,624 | 78,286 | 1 / 0 |
| 41 · typed-default + ctrl + range | 1,736 / 975 | 58,219 | 72,602 | 73,624 | 70,451 | 3 / 2 |
| 37 · direct combination | 3,276 / 1,735 | 52,878 | 66,208 | 69,181 | 64,592 | 10 / 6 |
| 39 · then egg | 3,276 / 1,735 | 52,878 | 66,208 | 69,181 | 64,592 | 10 / 6 |

The [matrix](experiments/simplifier/matrix.csv) separates both populations
for **every** arm, including exact applicability as changed proposals, ties,
expansions, budget stops, merges, eligibility, fallback and incremental
counts. A tie includes unchanged or guarded inputs. It does not establish a
missing implementation. `control-literal` lengthened six exploration rows
and one held row in the broad screen. All five together lengthened five
exploration rows. The direct combination had no expansions against v4.

| Execution panel | Arm 37 wins / ties / losses | Eligible v4 → 37 | Merges v4 → 37 | Common IDs | Draw saving |
|---|---|---|---|---:|---:|
| Explore originals | 24 / 10 / 0 | 32 → 33 | 6 → 9 | 18 | 20.95% |
| Explore full | 177 / 73 / 0 | 250 → 250 | 9 → 34 | 47 | 17.92% |
| Hold originals | 6 / 7 / 0 | 13 → 13 | 0 → 0 | 13 | 6.03% |
| Hold full | 108 / 52 / 0 | 160 → 160 | 4 → 22 | 46 | 18.27% |

No arm lost an eligible audit on this panel. A024000 added an eligible ID in
several arms. That ID earns zero credit in common-pool weights. Held-back
full-match expected totals under uniform sampling were 79,212 → 65,239
(rounded). The observed proxy direction holds without draw noise. This does
not give the missing live sampling distribution.

### Interactions

Arm 37 includes the five native trials, all eight first direct probes, then
bounded terms. The following order measures the **increment over the preceding
row** in a deliberately inclusive experiment. A weak family can be redundant
later. No row advances the production baseline or plateau counter.

| Step | Explore O / F saved | Hold O / F saved |
|---|---:|---:|
| 3 · empty-branch over v4 | 0 / 0 | 0 / 623 |
| 17 · add typed-default | 1,459 / 1,913 | 0 / 3,360 |
| 18 · add loop-liveness | 0 / 0 | 0 / 0 |
| 19 · add empty-loop | 0 / 138 | 307 / 25 |
| 7 · add control-literal | 5,870 / 5,736 | 4,136 / 4,738 |
| 20 · add ctrl | 4,859 / 3,655 | 0 / 4,058 |
| 21 · add range | 0 / 1,375 | 0 / 481 |
| 29 · add rse | 0 / 168 | 0 / 0 |
| 30 · add copy | 1,130 / 275 | 0 / 0 |
| 31 · add sink | 0 / 0 | 0 / 0 |
| 22 · add tail | 0 / 0 | 0 / 0 |
| 32 · add cancellation | 0 / 768 | 0 / 846 |
| 23 · add factor | 0 / 74 | 0 / 240 |
| 37 · then bounded terms | 693 / 353 | 0 / 64 |
| 39 · then egg | 0 / 0 | 0 / 0 |

Two checks help interpret this order. Swapping the last direct step for egg
(arm 38 over 23) saved 693 / 82 on exploration and 0 / 64 on holdout.
Following bounded terms with egg saved zero even on the broad structural
totals. The smaller arm 41 omits literal materialization, loops and arithmetic
rewrites. It cut full-match draws 9.99% and 10.85%, with no held original
gain. Adding copy then cancellation (42–43) saved a further 1,008 / 470
full-match tokens across the two splits. Check that gain again without copy.

On historical first indices v4 rejected 39 / 20. Arm 37 rejected 24 / 16,
including 10 / 6 newly failing events. Of its 40 rejections, 37 lost a
returned integer to fuel and three changed fuel exhaustion to invalid
operation. It also had 50 / 23 shared exhaustions and 102 / 55 improvements.
The lower total hides real regressions. These counts describe single indices,
never a substitute for fallback and qualification over full windows.

### Programs worth retaining as tests

References are unique audit prefixes within the frozen manifest. Expressions
below abbreviate the canonical writer syntax. Counts include EOS for the
entire target. These examples separate checks on real programs from generated
stress cases.

- **A024000** `a6a7644530dc`, history `a6ba77dfa70b`. The loop updates a
  bigint ignored by `return 1 − index`. V4 has 35 tokens. Liveness alone
  keeps the bound evaluation and yields 13. The combination gives 11,
  retaining `set c0 = to_control(index)`. The original matched 556 values and
  remained ineligible. The combined candidate matched all 1,001. The 34-token
  literal-only proposal instead exhausted fuel together with its original
  at 556. The fallback stayed ineligible. In a separate full-match start,
  `8f259dbefc27`, empty-loop alone gave 12 → 11.
- **A162256** `2d0b9f1216d9`. Delete the initial redundant `b0 = 0`,
  32 → 29. Keep `b0 ← b0 + 1 + bigint(increment(c0))` and the final use.
  **A361374** `a2d6beb79b` exposes the danger. The same redundant-store
  pattern lost integer 1,547 to fuel at 1,547 in a boundary probe.
- **A000012** `979980303f65`. Both arms are empty. Dropping a total
  condition removes the last use of a zero assignment, 17 → 4. Typed
  defaults alone reached the same result. **A189836** `47d217c6ce9f`
  went 17 → 12 by propagating an assigned one into the result. Sinking
  found the same win. The fitted 12 remains a parameter.
- **A144396** `3cc6c931eabf`. `increment(control 0)` becomes `control 1`,
  10 → 9. **A000290** `716e3e5200ac`. Disjoint ranges prove the test
  `0 = bigint(increment(increment(control 1)))` false. Both eager arms
  are total. Keep `index × index`, 15 → 6. **A024000** `ee15dea4325d`
  keeps `1 − bigint(to_control(index))`, since the conversion may fail.
- **A016813** `905e4dedb6ac`. The native literal switch lengthened
  13 → 14 against v4. Inspect the remaining `to_control(int 1)` after
  neighboring rewrites. **A284562** `0770e1726f28` lost an integer at
  7,912 under that switch. **A112802** `ad2014bfd370` did so at 956 under
  either small control folding or range propagation. These are first-index
  failures. Do not extrapolate them to every fit or give a shorter failure
  token credit.
- **A008586** `557b969f0b36`. `1 + (x − 1)` becomes `x`, 14 → 10.
  **A173267** `41c62ca61743`. Factor the shared index from two products,
  17 → 15 with both fitted slots intact. **A135705** `cf7003d85432`
  exposes `(p1 − 1) + 1` beneath another sum, 14 → 10. **A158386**
  `0efa35e54deb` needs both association and factoring. Rewrite
  `(index × p0 + p1) + p0 × p0` as `(index + p0) × p0 + p1`,
  14 → 11. Keep both slots, bound here to 676 and −456975. The simple
  adjacent factor rule misses this. Both bounded terms and egg find it.

The 29 generated probes use eight signed inputs (−3, −1, 0, 1, 2, 3, 7, 12).
They include a dead store beside a carried update (27 → 23), eager failure
versus a lazy untaken arm, zero trips, evaluated bounds, exit counters,
overflow, old and new reads, join disagreement and refitted guards. With
equal p0/p1 bindings the distinct slots stayed distinct. Changing a cast
argument from 1 to −1 or 2³¹ restored the fallible evaluation. The existing
low-fuel 2,100 test and lazy/eager literal tests also passed. These fixtures
do not qualify any real program.

### Costs and repeatability

Linux x86-64, four CPU quota cores on Xeon Platinum 8573C, Python 3.12.14,
Rust 1.100.1, one OpenMP and MKL thread. The first run spent about 240 s
inside comparison and 141 s in the qualification portion across distinct
cases, including preparation and reuse effects. These are summed elapsed
times. Full-match structural screening medians / p95 in microseconds were
69 / 223 and 88 / 246 for v4, 377 / 1,354 and 339 / 1,092 for arm 37,
543 / 1,807 and 496 / 1,557 for arm 39, exploration then holdout. The
prototype includes Python and subprocess I/O. An integrated Rust runtime
cannot be inferred from these numbers.

Egg alone ran 19,559 graphs and hit a budget on 148 programs. After arm 37
it ran 15,364 graphs, 30,179 runner iterations and 111,480 aggregate final
graph sizes with 63 budget stops. No additional weighted gain justified the
extra work, dependency or replay risk. A fresh run with the same manifest
reproduced every non-timing field of 298,807 structural rows, 19,651
execution rows, 32,422 first-index rows and 29 stress rows. All 172 matrix
rows matched except timing. The existing Rust simplification suite passed
18 tests. The comparison-rate, rewrite-study and authenticated G52 Python
suites passed 31 + 6 tests. PyTorch warned that NumPy was unavailable.
These checks do not train or score a model. A fresh extraction reproduced
the manifest, and rerunning all nine Binaryen passes reproduced every
non-timing metric.

## Disposition and remaining work

1. **Prioritize loop liveness and empty loops together in research, switch
   them separately.** Liveness gave 389 wins on original structures, an
   eligibility recovery and no incremental common-ID weight here. Empty-loop
   had a small measured gain. Both need many more long, stateful authenticated
   windows. Empty-branch merits a separate test on if-rich data because this
   execution panel has zero exploration statement-if rows by the primary shape.
2. **Prioritize typed defaults, small control folds and proven ranges** for
   measurable simplification. Each shortens many programs. Guard the specific
   fuel regressions before considering any switch. **Keep control-literal
   quarantined** until a restricted version removes expansion and loading
   risks without losing the structural benefit.
3. **Pursue guarded cancellation, factoring and bounded terms** in that
   order. Margins are small, so require incremental confirmation and stop
   when marginal evidence runs out. **Do not integrate egg.**
4. **Defer copy propagation, redundant sets and single-use sinking** behind
   stronger marginal tests. Copy overlaps sinking. Redundant sets introduced
   ten first-index failures. Sinking added nothing after copy. **Reject common
   tail motion** for now. Only a synthetic case improved. Keep explicit CSE,
   local packing and WASM optimization outside the implementation plan.
5. Missing evidence is a larger authenticated catalog and original bindings
   for full-match starts, representative live draws with stateful memberships,
   long loops, supplements, refits, confirmation of restricted variants on
   fresh groups, and integration cost on CPU copies. Use any already returned
   evidence first. No additional HIP command or upload is required by this
   investigation. Only a separate controlled model study could establish
   learning or generalization improvements.
