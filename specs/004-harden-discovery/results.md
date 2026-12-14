# Spec 004 · CPU evidence

## T001–T002 · Baseline

At `d20b764c` on Linux with Python 3.12.14 and Rust 1.100.1 the
[focused commands](quickstart.md#2-establish-the-cpu-baseline) passed 18 Rust
and 55 Python tests. Existing warnings reported unused Rust catalog members and
missing optional NumPy. The installed guest SHA-256 is
`df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2`.
Use the separate verified G52 guest for historical replay.

The [input checks](quickstart.md#3-check-the-g52-inputs) verified the 19 parts,
v4 review, model publication and tensor digest against the [receipts](research.md).
The compact weights support inference. Complete qualification requires the pinned
catalog and continuation requires a full save and reachable histories. The selected
success and failure extracts cannot measure prevalence or training draw weights.
No HIP commands or uploads.

## T003–T010 · Study 9 throughput baseline

Use the [quickstart](quickstart.md#3-check-the-g52-inputs) evidence directory.
Run each command in a new output directory.

```bash
python scripts/discovery-study.py inventory --evidence "$EVIDENCE" --output "$WORK/inventory"
python scripts/discovery-study.py windows --evidence "$EVIDENCE" --output "$WORK/windows"
```

The saved endpoints reconcile to 706 first qualifications (10 / 292 / 404 by
increasing band), 66,490,692 submissions and 702,911 optimizer steps. Active
time was 67,223.807 seconds including saves versus 67,328.048 seconds elapsed.
The historical receipts cannot isolate save stalls. This gives 989.09 proposals
and 10.46 steps per active second, 10.62 IDs per million, 0.001004 per step
and 37.8 per active hour. The 85 cross-target and 611 direct first events
have route information. The ten short events lack that breakdown. The overlapping
live log adds 29 IDs beyond G52, excluded from the saved comparison.

**Decision.** Keep the saved window as a counter reconciliation test. Freeze
the [paired timing defaults](contracts/measurements.md#timing-and-acceptance)
and matched inputs before comparing any change. No inference of adaptation
follows from the totals.

For a new save use `windows --state PATH --from-generation N --generation M`
with `--output`. Use endpoints within one run, settings period and clock scope.
The new clock starts after recovery and measures through generation commit.
The time spent finishing publication and export is included at the next sample
if the session continues. Offline conversion starts a new timing period.

## T011–T018 · Study 1 historical replay

Use the [path-matched guest and evidence](quickstart.md#3-check-the-g52-inputs).
The optional `--rules compact` runs a fresh compaction-only probe after the
historical pass. Omit the flag to replay only. To include the external regression
in pytest, export both variables and run `python -m pytest tests/test_rewrite_study.py`.

```bash
python scripts/discovery-study.py replay --evidence "$EVIDENCE" --guest "$GUEST" \
  --output "$WORK/replay-compact" --rules compact
```

Every referenced rejection reproduced at its recorded first index, with the
same ordered outcomes and integer values. Counts overlap between eras.

| Rejections | Events | Bound pairs | IDs | Integer lost to fuel | Fuel to invalid operation |
| --- | ---: | ---: | ---: | ---: | ---: |
| Converted G1 | 114 | 108 | 53 | 114 | 0 |
| Live G2–52 | 460 | 396 | 253 | 457 | 3 |
| Combined | 574 | 494 | 277 | 571 | 3 |

Both sides exhausted fuel on a further 256 inconclusive events (255 pairs,
170 IDs). Eight interrupted workers lacked history. Among the 574 rejections,
the archived qualification stopped on 430 catalog mismatches, 141 fuel failures,
one invalid operation and two verified ends. These are historical qualification
outcomes. Only the pair comparison was rerun.

The [permanent witnesses](../../crates/oeis-core/tests/g52-boundaries.jsonl)
retain one index and both typed programs per case. They include the two
source-end A000004 cases at 982 and 976, A096053 at 844, and the three
changed errors at A025469 (5,137), A193989 (1,698) and A100178 (5,139).
The guest ran with 10,000,000 fuel and 64 MiB. The external regression checks
the witness keys and every recorded difference. Local `cases.jsonl` links
each event to the bound original and proposal in the verified history. The optional
`trials.jsonl` keeps the new proposal and trace separate.

The compaction-only probe rejected 62 of the 574 cases. It agreed at 509
single indices and was inconclusive at three. This sample overrepresents
failures. Neither these counts nor the 48-seed grammar and binding test
measure the production failure rate.

**Decision.** Keep full checking. Leave admission safety open until the
ordered comparison and independent qualification checks in T019–T021.
No rule semantics or production rates changed.

## T019–T021 · Full comparison and independent qualification

`frozen-comparison/v2` records ordered input and source identities, actual
published and supplemental coverage, recoveries, first decisive difference
and the retry decision. A worker or source failure remains retryable. Exact
dual exhaustion settles fallback only. Earlier receipts retain their own
policy and dispositions.

`typed-rewrite/v4` preserves operand order and the local layout while any
loop remains. Recheck after pruning. A000004 exposed repeated asymmetric
arithmetic costs and A096053 exposed the cost of local initialization.
Run the following with the [G52 variables](quickstart.md#3-check-the-g52-inputs).

```bash
python scripts/discovery-study.py replay --evidence "$EVIDENCE" --guest "$GUEST" \
  --output "$WORK/guarded" --isolate
python -m pytest -q tests/test_g52_qualification.py tests/test_comparison_rates.py \
  tests/test_rewrite_study.py
```

All 574 historical rejections and 256 dual exhaustions reproduced before
probing the current rules. The 12 isolated, 12 all-except-one and combined
runs supplied 14,350 probes on the rejection indices. Each isolated
`commute` or `compact` run kept the executable unchanged in all 574 cases.
The combination kept 328 unchanged, agreed at 184 single indices and
rejected 62 proposals across 53 IDs (59 lost integers and three changed
errors). Isolated rejections occurred for `compare` (1), `select` (15),
`add-zero` (16), `multiply` (13), `cancel` (10), `cast-round-trip` (1)
and `dead-store` (11). Counts overlap. These observations require full
comparison for all remaining changes, including simple arithmetic identities.

The [four-source test](../../tests/test_g52_qualification.py) reconstructs
candidate b-file bytes including trailing newlines. The SHA-256 of each
matched both the pinned Git LFS pointer and the corresponding G52 audit.
Both historical A000004 proposals were rejected. Each original passed all
1,001 published positions. Three positive control proposals recovered
integers at 993 (A028310), 42 (A321421) and 1,317 (A040002) positions and
qualified on 10,001, 1,001 and 10,001 published pairs respectively.

The seeded differential check uses 96 draws (4052–4147) with two binding
patterns on four signed indices. Splitting by canonical structure produced
73 evaluation and 21 held-back structures. No unexplained differences
occurred. Reversing the fixture order across cache restart preserved
selections and qualification. A parallel worker can also cache a completed
comparison just before interruption. The [resume test](../../tests/test_requalification.py)
verifies each journal and audit digest against its own evidence before
comparing decisions. Only the recorded fresh or reused mode may differ for
that comparison. No reduced rates were tested.

**Decision.** Keep the two loop safeguards and 100% comparison. Only the
four authenticated controls above support full historical qualification
claims. Leave broader qualification and deployment open.

## T022–T024 · Opt-in simplification experiments

The default set still has 12 rules. All five new switches require explicit
selection. Changed executables still require 100% comparison and the
selection still needs independent qualification.

The [round tests](../../tests/test_rewrite_study.py) regroup eligible
bindings by entry and resulting structure, apply the existing winner
preference and count target tokens including EOS on each supplied draw.
The stopping test needs two successive accepted rounds with less than
1% savings each and no material runtime gain. Two probes of the same
baseline do not qualify. Successive measured rounds belong to T025.

### Loading cost of control literals

For each expression below, use a single return at index 0. Compare two
copies of its frozen package with the same fuel limit using
`_native.compare_frozen`. Binary search from 0 to 10,000,000 for the
lowest limit returning an integer. Both the installed and G52 guests gave
the same minima.

| Before | Fuel | After | Fuel | Extra fuel |
| --- | ---: | --- | ---: | ---: |
| `(to_bigint (control 0))` | 1,889 | `(int 0)` | 2,435 | 546 |
| `(to_bigint (control 1))` | 1,821 | `(int 1)` | 2,367 | 546 |

The [fuel tests](../../tests/test_comparison_rates.py) exercise both at
2,100 fuel. At the normal limit, even a never-taken branch incurs literal
loading before execution. This loses an integer at index 908,870, so the
original wins. In a loop with eager `select`, removing repeated conversions
recovers 0 at index 100,000. Each winner qualified on all 21 fixture pairs.

### Historical first differences

```bash
rules=$(python -c 'from oeis_learn import _native; print(",".join(_native.REWRITE_RULES))')
python scripts/discovery-study.py replay --evidence "$EVIDENCE" --guest "$GUEST" \
  --output "$WORK/all-switches" --isolate --rules "$rules"
```

After reproducing the historical rejections and dual exhaustions, the
17 individual, 17 all-except-one and combined runs checked 20,090 cases
at the 574 historical rejection indices. Rows below count events.

| Switches | Identical executable | Agreement at index | Rejected | Inconclusive |
| --- | ---: | ---: | ---: | ---: |
| `loop-liveness` | 178 | 387 | 9 | 0 |
| `empty-branch` | 574 | 0 | 0 | 0 |
| `empty-loop` | 495 | 78 | 0 | 1 |
| `typed-default` | 469 | 88 | 17 | 0 |
| `control-literal` | 258 | 295 | 20 | 1 |
| All 17 | 34 | 492 | 48 | 0 |

The combined rejections affected 38 IDs. There were 45 integers lost to
fuel exhaustion and three changes from fuel exhaustion to invalid operation.
Across all 35 runs every rejection fell into one of these two classes.
Single-index probes cannot establish eligibility or net savings.

The [combination tests](../../crates/oeis-core/tests/simplification.rs)
repeated all 35 rule sets on 48 seeds and two binding patterns, checking
idempotence, grammar and binding provenance. The signed-index differential
test also passed with the expanded rule set. Keep the five switches opt-in
pending the successive held-back study.

## T025–T029 · Successive rounds, indexed execution and coverage

Use the quickstart `round` and `rates` commands with the G52 guest, catalog
and JSONL panels. Each row identifies an audit by `origin`. These panels
use A000004 source bytes authenticated as in the four-source test.

- For round, use audit prefixes 0fbe9f04 (held_back) and e2e9572a
  (evaluation). Optional `draws` lists observed draw ordinals for the
  origin. Without that data we used 256 proxy draws per split with seed
  4052. All five switches ran against the default baseline. Loop liveness
  reduced held-back tokens from 6,912 to 2,816 but evaluation stayed at
  1,024. Other switches left token counts unchanged. No accepted change,
  no merges or eligibility changes and no two-round stopping claim.
- For rates, use e2e9572a and 0635bdce in that order with `prior: true`
  on the second to reconstruct one exact prior verdict. Start each arm
  with private writes and empty indexed answers. Discard the exploratory
  run overlapping round measurements. After warming compilation run
  three repeats in alternating order, including selection and qualification.

| Requested | Mandatory median seconds | Hypothetical median seconds | Hypothetical paired gain | Historical missed events / IDs | Traces never detected |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0% | 0.503 | 0.586 | −9.96% | 574 / 277 | 94 |
| 10% | 0.548 | 0.489 | −8.59% | 14 / 6 | 2 |
| 25% | 0.516 | 0.528 | −2.01% | 14 / 6 | 2 |
| 50% | 0.582 | 0.509 | +1.76% | 0 / 0 | 0 |
| 100% | 0.488 | 0.562 | 0% | 0 / 0 | 0 |

The mandatory runs made one fresh check and reused one exact result each.
At 100% these stages cost median 97.88 ms and 0.65 ms. The hypothetical
trial left the fresh case unchecked at 0% and 10%. Neither current case
exposed a defect. No gain cleared baseline spread (14.99% mandatory and
24.08% hypothetical). A two-case panel cannot price full trainer throughput.

The historical stress test uses the archived position digest, generation
and export order. It expands mandatory coverage only after a sampled loss
implicates a rule. Both eligible source-end fallbacks escaped at 0%, 10%
and 25%. Detection work is recorded by trace. Elapsed historical delay
is unavailable. This selected sample cannot estimate a population risk.

The injected fault passed all published terms but changed a supplemental
value. Withdrawal excluded the unchecked donor and restored the independently
qualified original while retaining the unrelated example. **Keep 100%.**
FR-013 requires maintainer authorization for the exact version and rules,
safety evidence and material benefit. None of these trials grants trust.
The representative study remains open pending real draw pools and a larger
authenticated sample.

## T030–T038 · Rebuild and reuse checks

The CPU fixture rotated the selected checkpoint while the writer committed
a newer generation in WAL mode. Capture retried the head, verified the G2
bundle against the G2 database and released the source read transaction.
A second conversion retained the earlier original and the later visit after
relocation. Summarizing 20,000 synthetic ledger rows peaked at 25,371 bytes
of Python allocations under tracemalloc. This excludes SQLite allocations,
snapshot files and publication, so it cannot set a workstation space budget.

The [remount check](../../tests/test_g52_qualification.py) resolves G3
A000982 from the earlier root despite a different record in the current
root. It verifies the SHA-256 history key beginning `d4854db3`, ordered
input digest beginning `1da761bb` and both lowered packages. The archived
guest returned 3,001 matching integers at indices 0 through 3,000.
This checks pair agreement only. Busy, missing, corrupt and cyclic history
cases have separate tests.

The Python rebuild entry point accepts `history_roots` for remounted
dependencies, `tested_seed` for a read-only prior cache and `selective=False`
for an independent pass over originals. Use a fresh destination or
report-only call for the exhaustive control. Existing journal resume keeps
its committed inputs. The launcher maps colon-separated `OEIS_HISTORY_ROOTS`
to distinct read-only paths. No launcher or training state was switched.

The four-input test observed two completed fallback audits, one pending
comparison retry and two unresolved inputs. Repairing the latter two
preserved the pending comparison. The final retry survived a simulated
disk-full write and converged to the exhaustive counts without repeating
the settled dual exhaustion. The tested/v2 cache ignores older disposable
records and verifies the complete key and a digest over that key and result.
A changed rule set recomputes normalization even if an old trace lacked
the new rule. A corrupt comparison, qualification or extension repeats
only the affected check.

The G1–G3 source fixture checks a repaired history and a stronger binding.
The CLI, interrupted advancement and four cutover refusal contracts await
T043, T042 and T045 respectively. The six dependent tests activate when
those entry points exist. Production migration remains unverified.
