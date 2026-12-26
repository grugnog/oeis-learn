# Simplification evidence

These are archived experiments. Reproduce each run at its recorded revision.
The [driver inventory](retirement.md) identifies the final research checkout.

**Current decision.** Use the [guarded v6 selection](#follow-up-decision-before-convergence)
for current training and maintenance. The following frozen result describes
the earlier decision at `f6b0645a`.

**Original decision.** The combined trial saved 2,442 writer bits
and 941 lowered bytes across 74 changed bindings in the reserve. It
could establish full paired outcomes for only 66 of 9,028 recipient
pairs, and three of those windows were inconclusive. No trial demonstrated
additional donor reuse. Keep all seven new switches outside ordinary
sampling and maintenance.

## Registration and scope

The [frozen registration](rewrite-freeze.json) records all seven isolated trials, three
interactions, the combined trial, source inputs, matching projection, equal limits,
implementation files, fallback conditions and adoption criteria. Its canonical
JSON SHA-256 is
`4c635d05672352c28ad31a42fa93a96343527fe11ea782af7a992c26fefe0533`.
Registration preceded inspection of reserved trial outcomes. The
[study](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/rewrites.py) refuses a different registration, including changes to
the trial order, policy, implementation or rules. The full confirmed set uses
the same pre-existing connected split as [the validation protocol](results.md).
Do not combine representative and reserved denominators.

The trial starts with each recorded selected structure and its recorded assignment.
This isolates the effect of an additional simplification on the deployed output.
Run both visible searches over the complete 400,794-prompt projection. Compare
the original and replacement at every published position for the origin and
the union of both survivor sets where an authenticated original file is available.
Use the pinned source fragments, with study-only inventory metadata reconstructed
from the visible split and independent original pair count. A missing file
cannot establish equivalence. An unresolved visible search cannot establish
that the union is complete. Retain the original in either case.

Each side uses 16,000,000 fuel per input and 64 MiB of memory. Log the first
difference, first recovery and first unresolved pair with the exact original
and replacement bindings outside the repository. A shared wrong prediction
does not truncate the comparison. All supplemental probes are separate from
published positions and cannot count toward training. These are deterministic
checks. No elapsed or CPU timing comparison was performed.

## Exploration

The [survey](measurements.md#simplification-and-coordinated-edits) excluded any
component connected by exact selected, original or proposed structure to a
structure with first SHA-256 byte below 51. Its 18,800 exploration records
contain 18,606 distinct selected bindings, 4,279 records with fitted slots and
14,521 without. Only 692 records have a raw source in the independent panel.
The 59 prior differences and 896 dual exhaustions are enriched failure strata.
The older sample has 1,335 records and 1,043 distinct selected bindings.
Reapplying the existing 27 switches changed 921 of those older structures.

| Overlapping syntactic patterns | All exploration records | Uniform subset | Older distinct bindings after normalization |
| --- | ---: | ---: | ---: |
| Rows | 18,800 | 8,274 | 1,043 |
| Loops | 11,320 | 2,778 | 462 |
| Unread final control assignment | 4,740 | 1,069 | 438 |
| Of those, absolute-value conversion | 1,908 | 405 | 21 |
| Trailing assignment with a prior identical local-free evaluation | 692 | 168 | 40 |
| Unused declaration | 4,561 | 914 | 100 |
| Equal select arms | 1,116 | 403 | 5 |
| Single-store loop with a local-free right side | 264 | 62 | 30 |

The 168 uniform trailing-store cases would shrink from 49,828 to 43,618
writer bits by deleting that assignment alone. The new dominance test
separately proves that every path already evaluated the same expression
with unchanged operands and that the target is dead. A branch-only or
zero-trip-only prior evaluation cannot support deletion.

All eight exploration records for A342168 had unused declarations. Seven
ended with an unread control store and four used the absolute-value
conversion there. Of the 23 records for A096053, seven had unused
declarations and seven had trailing stores. Only one A342168 and two
A096053 records met the narrower repeated-expression test. These counts
describe candidate sites and do not establish safety.

On the uniform subset the existing 27 rules reproduced every archived
selection and assignment. Removing `literal-neutral` changed no final triple
of structure, assignment and slot map across all 18,800 records. Removing
`control-literal` changed 4,320 such triples and 6,440 traces. The disjoint
dispatch trial suppresses redundant speculative work only when the other
switch is explicitly enabled. The original switches remain independently
selectable. There is insufficient evidence to retire a historical switch.

## Boundary checks

The release Rust suites passed 41 simplification and nine comparison tests.
They include historical fuel regressions, refitted slots, eager and lazy
branches, intervening writes, aliases, nested loops, zero trips, signed
extremes and seeded typed generation under three resource settings.
Tests retain the absolute-value conversion trap at both −2³¹ and 2³¹.
The [minimized witnesses](../../crates/oeis-core/tests/simplifier-boundaries.jsonl)
include all 47 previous cases plus four synthetic proposals known to be unsafe.

| Guest fuel | Before | After | Change |
| --- | ---: | ---: | ---: |
| Literal trial, zero trips | 2,063 | 2,661 | +598 |
| Literal trial, one trip | 2,438 | 2,984 | +546 |
| Literal trial, 32 trips | 17,511 | 16,446 | −1,065 |
| A096053, index 0, unused native control only | 3,649 | 3,649 | 0 |
| A096053, index 844, unused native control only | 9,872,969 | 9,872,969 | 0 |

The literal trial lowered the module from 365 to 364 bytes and added a
literal load. Setup cost and per-iteration cost moved in opposite directions.
A096053 shrank from 397 to 393 bytes while preserving bigint initialization.
The unsafe historical deletion of the unused bigint also removed an
allocation. It spent only 3,555 fuel at zero, then exhausted all 10,000,000
at 844 while the original returned a value. Keep the initialization and
require paired evidence at equal limits. These cases cannot justify a
global literal threshold.

## Confirmation outcomes

The [aggregate receipt](rewrite-receipt.json) includes the exploration strata,
writer costs, lowered sizes, visible fuel and all rule combinations. The
[independent log check](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/rewrite_receipt.py) enumerates the frozen changes
again and checks the per-side counts, complete input coverage for available
windows, presence of the original entry, recipient uniqueness and every
trial denominator. Each rule and combination has its own denominator. A
binding can appear in several trials. The receipt SHA-256 is
`8e97146853a806ae1415e8d5b1702626c124d26b4a05b515ba276ed175637e42`.

| Panel | Bound rows | Changed trials | Recipient pairs | Missing originals | Full windows | Published positions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Representative | 128 | 18 | 871 | 853 | 18 | 12,911 |
| Reserved | 410 | 189 | 22,280 | 22,108 | 172 | 350,311 |

The representative panel takes the first recorded binding for each of the
128 entries in the existing seed-8 order. The reserve uses every one of
the 410 rows in its connected split. Fuel saved below is the difference
between the two visible searches under the same limits. The audit records
full paired outcomes separately. Missing means that an original was
unavailable in the supplied panel. Unresolved counts sum the unresolved
visible searches on each side and can count an entry twice. All 18 changed
representative trials and 189 changed reserved trials retained the original.
A row with zero changes provides no paired safety evidence.

### Representative panel

| Trial | Changed | Full windows | Missing | Unresolved | Bits saved | WASM bytes saved | Visible fuel saved | Originals kept |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `dominated-store` | 3 | 3 | 102 | 202 | 96 | 18 | 21,462 | 3 |
| `invariant-store` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `bound-conversion` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `same-arm` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `repeated-term` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `unused-local` | 5 | 5 | 304 | 410 | 48 | 21 | 0 | 5 |
| `disjoint-literals` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Dominance and invariant stores | 3 | 3 | 102 | 202 | 96 | 18 | 21,462 | 3 |
| Conversions, equal arms and repeated terms | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Both literal rules with disjoint dispatch | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Combined trial | 7 | 7 | 345 | 524 | 156 | 51 | 21,462 | 7 |

### Reserved panel

| Trial | Changed | Full windows | Missing | Unresolved | Bits saved | WASM bytes saved | Visible fuel saved | Originals kept |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `dominated-store` | 31 | 30 | 2,639 | 2,180 | 1,692 | 591 | 1,804,926 | 31 |
| `invariant-store` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `bound-conversion` | 1 | 1 | 134 | 84 | 12 | 5 | 13,929 | 1 |
| `same-arm` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `repeated-term` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `unused-local` | 45 | 37 | 6,926 | 2,892 | 474 | 213 | 0 | 45 |
| `disjoint-literals` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Dominance and invariant stores | 31 | 30 | 2,639 | 2,180 | 1,692 | 591 | 1,804,926 | 31 |
| Conversions, equal arms and repeated terms | 1 | 1 | 134 | 84 | 12 | 5 | 13,929 | 1 |
| Both literal rules with disjoint dispatch | 6 | 7 | 674 | 478 | 60 | 10 | 464,284,551 | 6 |
| Combined trial | 74 | 66 | 8,962 | 4,956 | 2,442 | 941 | 1,818,855 | 74 |

### Full-window outcomes and normalization

Cells give **representative / reserved** counts. The trace column counts
rule applications recorded by the normalizer. Each trial ran once per
binding, including unchanged bindings. The receipt breaks down traces
by switch and includes slot removals and any declined steps. Neither
trace length nor lowered size measures elapsed time.

| Trial | Trace steps | Agreement | Improvement | Rejected | Inconclusive | Recovered positions | Dual exhaustion positions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `dominated-store` | 3 / 34 | 3 / 30 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| `invariant-store` | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| `bound-conversion` | 0 / 1 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 1 | 0 / 0 | 0 / 819 |
| `same-arm` | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| `repeated-term` | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| `unused-local` | 5 / 52 | 5 / 35 | 0 / 0 | 0 / 0 | 0 / 2 | 0 / 0 | 0 / 9,934 |
| `disjoint-literals` | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Dominance and invariant stores | 3 / 34 | 3 / 30 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Conversions, equal arms and repeated terms | 0 / 1 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 1 | 0 / 0 | 0 / 819 |
| Both literal rules with disjoint dispatch | 0 / 10 | 0 / 1 | 0 / 0 | 0 / 0 | 0 / 6 | 0 / 347 | 0 / 62,157 |
| Combined trial | 11 / 120 | 7 / 63 | 0 / 0 | 0 / 0 | 0 / 3 | 0 / 0 | 0 / 10,753 |

Full-window outcomes count recipient windows. The last two columns count
published positions in windows without a first difference. At equal limits,
every replacement value beyond the original numeric count recovers an
exhausted input. Every remaining replacement exhaustion occurred on both
sides. A single such position makes the whole window inconclusive even
if the replacement recovered other positions.

### Decision under SC-005

All 18 representative windows agreed. In the reserve, 159 agreed and 13
were inconclusive. There were no observed changes of value, changes in
invalid operation or lost returns in either panel. The two sides exhausted
their limits together at 84,482 reserved positions. Four windows recovered
347 values, all in the literal interaction. Each of those windows also
had dual exhaustion. No recovery justified replacing an original.

The literal interaction recorded ten `control-literal` applications and
saved 464,284,551 visible fuel. Its isolated dispatch switch changed no
binding. The study cannot attribute the savings to the dispatch change.
The combined trial recorded 34 dominance steps, one conversion and 85
unused-local removals on the reserve. No trial dropped a fitted slot or
changed a known visible survivor set. Unresolved searches and missing
originals leave the full recipient sets unverified.

The frozen decision requires both complete evidence and independently
demonstrated donor benefit. No trial met those conditions. No candidate
entered the donor pool, training view or ordinary review inventory. The
study supplies no estimate of downstream discovery gains. At that point
the 27-switch inventory remained in use for sampling and staged review.

## Review and replay at the frozen revision

The A015936 historical witness returned a value in the original and exhausted
fuel in the replacement at index 1,226. The test replayed the archived
counterexample on the CPU under its original 10,000,000 allowance. The
publisher disabled the implicated switches, withdrew two dependent
recipient verdicts, kept the independent solution for both entries, restored
mandatory pairing and re-enrolled the original under explicit review.
After another save the failure export replayed one unique counterexample.
Exporting the same lower and upper generation returned zero cases.

Two further regression tests cover the universal rematch and the maintenance
transaction. A failed historical candidate restored the original at the
recorded limits and found both the requested entry and an additional
recipient. Another review finished its 24-term recipient, saved while the
135-term peer was still pending and reopened the saved generation. The
publisher committed the two recipient verdicts and review cursor together
in one membership generation. A canceled lease could publish neither.

## Reproduction

Reproduce the frozen study at `f6b0645a` with its matching optimized native extension.
Use private paths for the uploads, visible ranges, panel membership and
per-binding logs. The checked-in registration is the fixed input to both
confirmations. Creating a new registration after seeing outcomes cannot
validate these trials.

```sh
D=specs/008-expand-program-discovery
python "$D/study/rewrites.py" survey "$EXPORT" "$OLDER_REWRITES" "$PARTS/07-sources-001.zip" \
    > "$PRIVATE/survey.json"
for cohort in representative reserved
do
    python "$D/study/rewrites.py" compare "$D/rewrite-freeze.json" "$PANEL" "$INDEX" \
        "$EXPORT" "$PRIVATE/$cohort.jsonl" "$cohort" "$PARTS"/07-sources-00?.zip \
        > "$PRIVATE/$cohort.json"
done
python "$D/study/rewrite_receipt.py" "$D/rewrite-freeze.json" "$PANEL" "$EXPORT" \
    "$PRIVATE/survey.json" "$PRIVATE" "$PRIVATE/receipt.json"
cargo test --locked --release -p oeis-core --test comparison --test simplification
cargo test --locked --release -p oeis-core --test simplification literal_dispatch_and_native_locals -- --nocapture
python -m pytest "$D/study/test_rewrites.py" tests/test_rewrite_failures.py tests/test_comparison_rates.py
```

## Follow-up decision before convergence

The maintainer requested another decision after the frozen comparison.
The original registration, result and reproducer remain pinned at
`f6b0645a`. This is a follow-up using previously seen panels. It cannot
provide a second independent estimate of generalization.

The new inventory adds four switches to the existing 27. Eliminating
redundant work or representation is useful under SC-005 without a further
claim of donor benefit.

| Addition | What it does | Evidence and restriction |
| --- | --- | --- |
| `dominated-store` | Removes a dead assignment when the expression already ran on every reaching path and its operands have not changed. | 933 exploration traces gained this rule. An evaluation in a possibly skipped branch or loop cannot establish the proof. |
| `unused-local` | Removes never-used native control and boolean locals, including in programs with loops. | 2,080 exploration traces gained this rule. Bigint initialization is preserved because allocation can affect later execution. |
| `bound-conversion` | Removes a conversion to control and back when both bounds are proved. | One exploration trace gained this rule. Recheck after every fit. A nonnegative absolute value can still exceed the upper bound. |
| `disjoint-literals` | Skips the redundant neutral-literal pass when the broader literal rule already handles it. | Removing this switch changed zero selected bindings and zero traces on all three panels. It has no independent claim to the earlier literal fuel savings. |

Counts of participating rules overlap. The isolated invariant-store, equal-arm
and repeated-term trials changed no confirmed binding. Those switches remain
outside the current inventory.

### Incremental effects of v6

Start with each recorded **original** and fit. Normalize once with the 27
switches and independently with all 31. Compare structures and assignments.
Reapplying v6 to the previously selected program produced the same selection
as v6 on the original in every row. All incremental changes reduced writer
bits. Use separate denominators for each panel.

| Panel | Rows | Previous selection differs from archive | v6 differs from archive | v6 differs from previous selection | Incremental bits saved |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | 18,800 | 955 | 2,807 | 2,144 | 60,000 |
| Representative | 128 | 0 | 7 | 7 | 156 |
| Reserved | 410 | 12 | 84 | 74 | 2,442 |

A preliminary comparison against the archived selection mixed in earlier
changes. It was stopped and omitted from the paired totals. Ten reserved
rows had identical results under the two inventories despite changing from
the archive. Two other rows changed both times. The comparison below starts
at the 27-switch output, which isolates the incremental effect. The live
guard always starts with the actual bound original, including when the
previous inventory would also have changed it.

For each incremental change on the two confirmation panels, run both
visible searches, take their union with the origin and use the same pinned
source files, full windows and equal limits as above. A missing or
inconclusive comparison supplies no safety evidence for that case.

| Panel | Recipient pairs | Missing files | Complete windows | Agreement | Inconclusive | Published positions | WASM bytes saved | Visible fuel saved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Representative | 352 | 345 | 7 | 7 | 0 | 4,849 | 51 | 21,462 |
| Reserved | 9,324 | 9,258 | 66 | 63 | 3 | 115,258 | 940 | 1,804,926 |

No complete window contained a changed number, changed invalid operation,
lost answer or recovered answer. Both programs exhausted fuel at the same
positions on A261231 (8,541), A330633 (8,062) and A139128 (1,393). These
17,996 positions represent three inconclusive windows. The comparison with
the archive suggested 538 recovered answers on A330633. Rerunning the
previous inventory already recovered all 538.

The 74 reserve changes included 34 dominated-store applications in 31
traces and 86 unused-local applications in 73 traces. All three joint
exhaustions were in the latter group. No incremental conversion appeared
on either confirmation panel. The dispatch switch changes the work of
normalization and has no independent trace step. The reserved visible
searches used 729,379,789,410 fuel before and 729,377,984,484 after.
This small saving cannot establish a throughput improvement.

Neither panel gained or lost a known visible recipient. The two searches
reported 524 unresolved entries on the representative panel and 4,938
on the reserve, counting both sides. The missing counts refer to
binding/recipient pairs outside the uploaded original files. The study
kept the original in **every** case because the complete recipient set
could not be checked. The results support enabling candidates under a
runtime guard. They do not certify the trial rows for import.

A reproduced wrong integer or change between an invalid operation and
a value requires a fix and quarantine. A fuel loss rejects the affected
selection and is a reason to review the rule's costs. It does not by
itself establish an algebraic error. Record recoveries even in windows
that later fail. Never award credit for missing inputs or a comparison.

### Runtime evidence

* The A015936 regression now restores the original and finds both recipients,
  keeping other uses of the rule enabled. A separate test introduces a wrong
  integer or an invalid operation at index 1,226. Both variants reproduce the
  error, withdraw the two dependent claims and retain independent evidence.
* A staged re-simplification test deliberately recovers a value at index 24,
  loses one at 25 and changes an integer at 26. All three witnesses replay.
  The later error quarantines the trace. Staging awards no training credit.
* Another test recovers 25 values under the same 1,800 fuel allowance in
  ordinary training, simplify-only review and joint review. Each run retains
  its counts across restart. A canceled job and a new request can share an
  exact completed result while keeping their histories distinct.
* An incorrect replacement can also lose the only match or lose a second
  sequence while still matching the first. A survivor list cannot verify the
  inputs used to exclude other recipients. Repeat those visible probes for
  changed proposals, share identical original calls and save unfinished work.
  Full origin tests on pure misses remain opt-in.

The extra work depends on published lengths and how often changed programs
match. Each uncached full position requires two executions before independent
qualification. A visible probe reuses the candidate answer. The monitor
separates affected positions from affected windows, with fresh and reused
results split by work source. A rule name in a multi-step trace identifies a
participant. Inspect the replay before deciding which rule needs a fix.

### Reproducing the follow-up

Use the [archived study and its bindings](https://github.com/grugnog/oeis-learn/tree/245386b04a1d011b78bbe9e54faa7c2d012cf84d)
with the same private files as the original confirmation. Keep the frozen registration
unchanged. With the index and sources open as in `study/rewrites.py`, use
this per panel. Set `path` to a new private log, `name` to `representative`
or `reserved`, `data` to the export and `split` to the decoded panel file.
The second assertion binds each incremental comparison to the program
selected by the real policy.

```python
from oeis_learn import _native
from rewrites import cohort, normalize, run_pairs
from rewrite_receipt import audit, expected_bindings

rules = list(_native.DISCOVERY_REWRITE_RULES)
previous = list(_native.REWRITE_RULES)
key = lambda row: (row["structure"], row["assignment"])
changes = []
for number, row in cohort(data, split, name):
    original = row["rewrite"]["original"]
    old = normalize(original, previous)
    current = normalize(original, rules)
    assert key(current) == key(normalize(row, rules))
    if key(current) != key(old):
        assert key(current) == key(normalize(old, rules))
        changes.append((number, dict(row, structure=old["structure"], assignment=old["assignment"])))
expected, _ = expected_bindings(changes, [rules])
with path.open("x") as output:
    counts = run_pairs(index, reader, files, changes, dict(trials=[rules]), output)
with path.open() as log:
    print(counts, audit(log, counts, expected))
```

## Convergence check of actual original inputs (T175 and T196)

This additional CPU comparison starts at the **pre-rewrite binding**. The
incremental study above answers a different question about changes relative
to 27 switches. Its counts cannot certify original-to-v6 agreement.

Within each existing panel sort by SHA-256 of `original 8 <row number>`.
Take the first twelve and retain the first additional witness of each
enabled switch seen alone or in the combined trace. Selection uses syntax
and the archived original assignment before reading verification outcomes.
This gives 14 representative and 13 reserved bindings. The reserve is
disjoint from exploration. It has already been used in earlier studies,
so this is a small diagnostic check with enriched cases. It cannot estimate
population incidence. All 135 attempted selections agree with the live
`select_bound` candidate including the executable, assignment and trace.

| Panel | Switches | Changed | Required pairs | Missing sources | Positions compared | Complete agreements | Inconclusive | Guard CPU seconds |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Representative | Bound conversion | 1 | 29 | 28 | 127 | 1 | 0 | 0.032 |
| Representative | Dominated store | 0 | 0 | 0 | 0 | 0 | 0 | — |
| Representative | Unused local | 1 | 32 | 31 | 1,001 | 1 | 0 | 3.075 |
| Representative | Disjoint literals | 0 | 0 | 0 | 0 | 0 | 0 | — |
| Representative | All 31 | 8 | 927 | 919 | 5,933 | 8 | 0 | 4.104 |
| Reserved | Bound conversion | 1 | 125 | 124 | 200 | 1 | 0 | 0.096 |
| Reserved | Dominated store | 1 | 125 | 124 | 200 | 1 | 0 | 0.111 |
| Reserved | Unused local | 0 | 0 | 0 | 0 | 0 | 0 | — |
| Reserved | Disjoint literals | 0 | 0 | 0 | 0 | 0 | 0 | — |
| Reserved | All 31 | 10 | 1,057 | 1,047 | 83,300 | 8 | 2 | 786.722 |

Each available window covered its complete authenticated source. The 18
combined windows gave no changed integer or invalid operation. In A387525
both sides exhausted 9,865 times in 10,001 positions. In A354030 the original
exhausted 59,292 times and the replacement 56,109 times in 65,539 positions.
The replacement recovered 3,183 values. Both windows remain inconclusive.
Thread CPU measures full paired comparisons alone, excluding matching,
scheduling and contention while descheduled. The long window makes a single
average misleading. No production speedup is inferred.

The conservative study requires the origin and union of visible matches on
both sides. In addition to missing files there were 450 and 616 unresolved
visible recipients respectively, summed over both sides and changed combined
bindings. Every changed binding kept the original under that test. Production
checks the selected survivors and each changed origin plus supplemental
visible probes, with a separate rematch on fallback. The study establishes
neither safe promotion for uncovered pairs nor the combined policy's yield.
The four isolated switch trials overlap the combined cases. Disjoint literal
dispatch alone has no opportunity to eliminate a duplicate pass.

The public boundary tests compare both isolated and combined selections on
49 signed positions for each of five conversion inputs and three structural
controls. They include zero and both sides of the signed control boundary.
They do not substitute for the unavailable catalog windows.

### Reproduce with the current study code

Keep the earlier registration and receipt at their producing revision. Use
the input variables above and a new private directory. The checker rebuilds
the bound packages, repeats both visible searches, authenticates available
inputs, repeats each comparison and derives the decision independently.
A missing source, omitted entry, changed execution limit or unresolved search
cannot become a positive result by editing an aggregate count.

```bash
python "$D/study/rewrites.py" freeze --original "$PRIVATE/current.json"
python "$D/study/rewrites.py" survey "$EXPORT" "$OLDER_REWRITES" "$PARTS/07-sources-001.zip" > "$PRIVATE/survey.json"
for cohort in representative reserved
do
    python "$D/study/rewrites.py" compare --original "$PRIVATE/current.json" "$PANEL" "$INDEX" \
        "$EXPORT" "$PRIVATE/$cohort.jsonl" "$cohort" "$PARTS"/07-sources-00?.zip \
        > "$PRIVATE/$cohort.json"
done
python "$D/study/rewrite_receipt.py" --original "$PRIVATE/current.json" "$PANEL" "$EXPORT" \
    "$PRIVATE/survey.json" "$PRIVATE" "$PRIVATE/receipt.json" "$INDEX" "$PARTS"/07-sources-00?.zip
```
