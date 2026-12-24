# Simplification evidence

## Registration and scope

The [frozen registration](rewrite-freeze.json) records all seven isolated trials, three
interactions, the combined trial, source inputs, matching projection, equal limits,
implementation files, fallback conditions and adoption criteria. Its canonical
JSON SHA-256 is
`4c635d05672352c28ad31a42fa93a96343527fe11ea782af7a992c26fefe0533`.
Registration preceded inspection of reserved trial outcomes. The
[study](study/rewrites.py) refuses a different registration, including changes to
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

## Review and replay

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

Run from the repository root with the matching optimized native extension.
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
