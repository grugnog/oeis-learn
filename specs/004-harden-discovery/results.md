# Spec 004 · Evidence and release decisions

[Current coverage](#current-coverage) · [Post-G84 results](#t199t204--post-g84-decisions-and-short-rehearsal) · [Phase 11 CPU validation](#t132--phase-11-validation) · [Integrated checks](#t089t091--integrated-cpu-checks) · [Workstation handoff](#t092t093--sc-013-workstation-handoff) · [Earlier decisions](#t094--decisions-by-study-and-release)

## Current coverage

For current commands use the [quickstart](quickstart.md). The command blocks
in this log are historical. Use each study's recorded revision or the
[pre-retirement tree](https://github.com/grugnog/oeis-learn/tree/535462c40f059e4bcb909ed024a6566128c2fdbf)
at `535462c4` for its code, tests and evidence scripts.

Each row answers a [required study](spec.md#required-studies-and-decision-criteria).
The task log below preserves the results under the rules and limits used at
the time. The [post-G84 decisions](#t199t204--post-g84-decisions-and-short-rehearsal)
supersede earlier defaults for new work. No experiment authorizes a live switch.
The [G52 scoping measurements](research.md#g52-measurements-from-scoping)
include the earlier lineage, sampling, throughput and storage observations.

| Study | Evidence and current decision | Limit or remaining question |
| --- | --- | --- |
| 1 · Safety | [574 historical rejections](#t011t018--study-1-historical-replay) reproduced. [Returned pairs](program-review.md#what-the-returned-programs-computed) show why independent OEIS checks and original fallback matter. | The archive scan checked references. Only the sampled programs had behavioral replay. |
| 2 · Rules | [All 27](program-review.md) shortened 365 of 489 starts and merged 88. New programs get 16M fuel. | The budget is provisional. Neither a discovery-rate gain nor an optimum was measured. |
| 3 · Requalification | [Advancing copies](#study-3-remeasurement) tested reuse and catch-up. G3 passed the [stopped switch](workstation-results.md#t233--approved-selection) and [post-cleanup restart](workstation-results.md#hip-cleanup-return). | An advancing production switch would still need arrival rates and pause budgets. |
| 4 · Comparison rate | [Keep 100%](#t025t029--successive-rounds-indexed-execution-and-coverage). Lower rates missed eligible fallbacks. | No exception was triggered. Material end-to-end savings remain unproven. |
| 5 · Recovery | [Direct missed 300 s](workstation-results.md#recovery-and-publication), triggering the sealed snapshot. The [combined rehearsal](#t213--combined-hip-return) took 415 s to restart. A later [disposable G4](workstation-results.md#hip-return) took 359.43 s. | These runs used different states. Cold and warm medians and incremental seals remain unverified. |
| 6 · Storage | [CPU](#t056--cache-layout-trials) and [device](workstation-results.md#storage) trials favor retaining SQLite and separating new cache writes. | Sustained growth and replacement cost remain open. Existing rollback data stays intact. |
| 7 · Recipients | [Keep exact local reuse](#t064t067--study-7-on-a-fixed-cpu-stream). The grouping trigger stayed inactive. | Capacity skips do not measure missed qualifications. |
| 8 · Workers | [Fixed splits](workstation-results.md#worker-splits-and-queue-pressure) gave no guarded winner. [Automatic startup](#t213--combined-hip-return) is the operator-selected default. Fixed 2/16/12 remains available. | Short HIP streams could not trigger the simulation. The CPU primary update ratio was 91.3%, below 95%. [Settled HIP training](#t213--combined-hip-return) missed both rate thresholds. |
| 9 · Learning | [Saved G34–52](#t003t010--study-9-throughput-baseline) reconciles 706 first IDs. G52 and G84 support paired sensitivity measurements. The HIP collection now includes the earlier G34 weights. | The local diagnostic panel lacks G34 weights, matched exposure histories and independent families for adaptation. |
| 10 · Compression | [Keep descriptive filters](#study-10--length-and-controls). Growth and repeated values change the ranking. | Zero independent forecasts. Prefix-only selection and unseen outcomes are needed for predictive claims. |
| 11 · Inputs | [Frozen-model probes](encoder-sensitivity.md) found reliance on all four main inputs. Retain them. | The qualification pilot has four families. The [broader diagnostic panels](local-research.md#how-does-the-budget-change-the-result) cannot establish generalization or benefits from retraining. |
| 12 · Keywords | [Filtered IDs and witnesses](#t071t080--studies-10-and-12--g52-rankings) matched on the checked extract. | Catalog-wide keyword coverage and magnitudes for all long IDs remain open. |

**Operator cost (SC-013).** The [first HIP return](workstation-results.md)
needed two retries. The short rehearsal covered a smaller scope. The final
combined run covered automatic sizing and the more detailed recovery
timings in [one command and upload](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#short-post-g84-rehearsal).
The CPU research required no additional workstation invocation.

The [stopped HIP build and review](workstation-results.md#stopped-maintenance-review)
completed in 9 h 49 min with 87.86 GiB peak extra allocation. The 898,986
inputs produced 466,456 representatives without any rejection or eligibility
loss. After separate approval, the [live switch](workstation-results.md#t233--approved-selection)
took one command and one upload. The new G3 passed recovery and replay.
The [T234 review](workstation-results.md#t234--retirement-review) verified
independent recovery and replay. The operator approved the complete list.
The [HIP cleanup](workstation-results.md#hip-cleanup-return) took one command
and one upload. It recovered G3 and freed 616.17 GiB net. The
[final checks](#t238--final-checks) close FR-031–036. The supported
workflow uses format 6 on CPU and HIP. The [first G4–G7 training review](#g4g7-fuel-and-worker-review)
checks live simplification alerts and worker deadlines after the switch.

## T001–T002 · Baseline

At `d20b764c` on Linux with Python 3.12.14 and Rust 1.100.1 the
[focused commands](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#2-establish-the-cpu-baseline) passed 18 Rust
and 55 Python tests. Existing warnings reported unused Rust catalog members and
missing optional NumPy. The installed guest SHA-256 is
`df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2`.
Use the separate verified G52 guest for historical replay.

The [input checks](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#3-check-the-g52-inputs) verified the 19 parts,
v4 review, model publication and tensor digest against the [receipts](research.md).
The compact weights support inference. Complete qualification requires the pinned
catalog and continuation requires a full save and reachable histories. The selected
success and failure extracts cannot measure prevalence or training draw weights.
No HIP commands or uploads.

## T003–T010 · Study 9 throughput baseline

Use the [quickstart](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#3-check-the-g52-inputs) evidence directory.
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

Use the [path-matched guest and evidence](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#3-check-the-g52-inputs).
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
Run the following with the [G52 variables](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#3-check-the-g52-inputs).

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

The [four-source test](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/tests/test_g52_qualification.py) reconstructs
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
comparison just before interruption. The [resume test](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/tests/test_requalification.py)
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

The [round tests](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/tests/test_rewrite_study.py) regroup eligible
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

The [remount check](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/tests/test_g52_qualification.py) resolves G3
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
Production migration remains unverified.


## T039–T043 · Requalification and advancement

The CPU tests interrupted an ordered batch and a G1–G3 advance. The last
reconciled interval survived. Ordinary resume stayed on G1. The explicit
advance checked the legacy prefix, revisited changed source evidence, and
selected the stronger G3 binding. A changed earlier summary failed the
prefix check. The sealed format-6 output retained the failed attempt and
the recovered original across a second direct conversion after the first
history was unmounted. Inspection preserved the final pending jobs, queued
draws, random streams and novelty period without submitting search work.

Use the [advancing archive commands](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#validate-a-disposable-advancing-archive).
A sample requires both `--sample N` and `--seed K` with `--report-only`.
Clean builds use a private sibling journal, separate writable history and
a staged directory on the destination filesystem. On interruption repeat
the command with the same paths and policy. A pending advance reports
its target and committed frontier. The original source stays available.

## T044 · Study 3 on four fixed CPU cores

Run the following from the repository root with a fresh output path.

```bash
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python scripts/benchmark-clean-state.py \
  --study "$WORK/storage" --fixture --batch 32 --repeats 3
```

For stopped reference panels replace `--fixture` with `--catalog C` and
one `--panel N=STATE` for each size. Supply distinct held-out structures.
The fixture used indexed sequences of 24 and 128 terms with authenticated
files, distinct fits and repeated attempts. Of 1,000 events, 400 were
identical, 400 agreed after rewriting and 200 exhausted the deliberately
small fuel limit on both sides. The 1,200-event panel wrapped each template
in a different expression. All 99 trials agreed on original identity,
selection, binding, qualification and winner within their panel. The logical
digest excludes comparison cache mode. No HIP command ran.

Median complete round wall seconds over three paired repeats follow.
The interrupted arm includes both attempts. Setup took 2.01, 0.53, 1.08
and 1.09 seconds in ascending panel size, including initial imports on
the first panel.

| Originals | Workers | Exhaustive | Selective | Interrupted and resumed |
|---:|---:|---:|---:|---:|
| 100 | 1 | 1.89 | 1.57 | 1.99 |
| 100 | 2 | 3.78 | 3.33 | 5.99 |
| 100 | 4 | 4.03 | 3.43 | 6.81 |
| 300 | 1 | 3.40 | 2.65 | 3.04 |
| 300 | 2 | 5.26 | 4.03 | 5.94 |
| 300 | 4 | 5.08 | 4.82 | 7.73 |
| 1,000 | 1 | 10.08 | 8.38 | 8.98 |
| 1,000 | 2 | 8.47 | 7.57 | 9.68 |
| 1,000 | 4 | 7.94 | 8.90 | 10.36 |
| 1,200 | 4 | 10.06 | 9.27 | 11.98 |

At 1,000 originals and four workers the selective median included 7.28 s
in evaluation, 0.14 s in grouping, 0.18 s in summarization, 0.53 s writing,
0.04 s sealing and 0.51 s verifying. Stage medians need not sum to the round
median. Instrumented evaluator times separate history and binding reads,
normalization, preparation, comparison and qualification. Native round trips
overlap those stages. Changing just the batch size from 32 to 8 gave 7.01 s.
Sharing native execution without the tested cache gave 6.79 s. Seeding a
fresh selective pass with earlier results gave 6.42 s. The arms alternated
order. Some later repeats shared the host CPU quota with tests on a separate
core. System file caches were uncontrolled. Withhold a speedup claim.

Peak observed private allocations at four workers were 13,627,392 bytes
exhaustive and 19,582,976 bytes selective. Including the retained source
and history brought the selective high water to 23,973,888 bytes. Keep
the original available throughout. These observations include WAL and
visible temporary files at stage and batch boundaries. Shorter transients
and anonymous spills may escape observation. There is no measured space
saving. The lowest selective peak at 1,000 was 19,415,040 bytes at two workers.

**Historical fixture estimates, superseded in Phase 11.** The original
calculation considered only selective trials and picked the four-worker
configuration tested on the larger panel. The slowest selective rates across the two largest panels
give a floor of 109.64 originals/s. The 51 G1–G52 saved intervals contained
a median 52.06 and maximum 58.72 qualification events/s including failures.
The fixture clears that arrival rate numerically. The workload mix differs
too much to establish sustained catch-up at the workstation.

Three disposable zero-backlog CPU switches at 1,000 originals took 5.96–6.28 s,
including 0.73–0.81 s for one clone update, save and reopen. Rollback took
0.22–0.30 s. Peak private allocation reached 23,871,488 bytes with the clone.
With a 25% margin and upward rounding, allow 12 s bulk, 29,839,360 extra bytes
and 9 s pause including rollback for this fixture. Charge additional backlog
at the measured service floor before applying the margin. Reprice on
representative panels with the actual storage volumes, interruption costs
and HIP continuation before considering maintenance.

**SC-005 remains open for G52.** All 1,000-event fixture rounds finished
within 6.10–17.97 s. The selected G52 extracts lack a complete authenticated
catalog and stopped checkpoint for the reference panel. Neither the
600-second reference goal nor production budgets can be certified from
the fixture. The benchmark never authorizes a switch.


## T045 · Authorized launch selection

The [maintenance entry point](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/scripts/clean-state-canary.py) keeps
its original no-argument conversion canary. The separate `select` and
`rollback` commands require their respective authorization flags. Review
the options with `python scripts/clean-state-canary.py select --help`.
The selected image digest must match the maintenance runtime's
`OEIS_IMAGE_DIGEST`. Use identical absolute paths for the maintenance
process and the launch host.

With `OEIS_LAUNCH_FILE` set, [run-hip.sh](../../scripts/run-hip.sh) reads
one locked JSON selection. The predecessor must already describe the
actual running configuration. It contains absolute `state`, `history`,
`catalog`, a list of `history_roots`, the immutable `image` digest, the full
`revision` matching its OCI label and the optional `conversion_history` path.
Both images must resolve before selection. Without this variable the existing
state, history and image overrides still apply.

Authorize maintenance separately after pricing the actual workload. Prepare
the candidate and catch up while the learner runs. After a clean stop the
command acquires the writer and launch locks, pins the final head, reconciles
the journal and checks the continuation. It trains, saves and reopens a
private clone. It validates the untouched candidate, rechecks the source,
history and budgets, persists a checksummed copy of the previous selection
and atomically replaces the launch file. The command never launches a
trainer. A failed validation leaves the predecessor selected. Rollback
checks both heads and refuses to discard any intervening candidate save.

Disposable CPU tests covered an incorrect run, a later save, a busy writer,
a failed continuation, altered candidate evidence and exceeded bulk, space
and pause limits. A successful switch selected the untrained candidate.
Rollback restored the exact previous selection, and a new candidate save
prevented rollback. A stub launcher verified the mount and image selection.
No live switch, HIP validation or trainer restart was performed.

The final combined CPU gate passed 27 tests covering advancement, cutover,
retry convergence, cache invariance, group repair and storage. An earlier
parallel resume exposed a timing-dependent cache-mode count in the logical
summary. The corrected report keeps that count in progress telemetry while
retaining the actual mode in each audit. The seeded reuse and worker-count
change tests passed on rerun.

## T046 · Advancing archive rehearsal

The CPU quickstart pinned G1, rotated its bundle out of live retention during a
second evaluation, resumed G1 with a different worker count, advanced to G3 and
repeated the request. The selective result, exhaustive rebuild and second
conversion agreed on the input decisions. The learner and optimizer, pending
work, parent winner, search draw, training rows and next four training draws
matched the source. The focused gate also covered withdrawal, repair, failed
switches, rollback and the workstation simulator. No live selection changed.

## T047–T049 · Recovery, retention and workstation tests

The publication tests interrupt twelve points including a simulated SQLite
full disk. Converted recovery also interrupts staging after sealing and checks
membership and six subsequent draws after rollback. Two cases still stop on a
bad head digest with an intact predecessor, one during activation and one with
a stale evidence seal. The tests expect these specific failures until T052.

The storage checks evict a writable normalization result, verify recomputation,
measure allocated WAL growth and require conversion verification to reject a
missing sealed cache. A reader holding G1 across publication retained its view
while a fresh listing saw G2. Replay and draws matched G1 after rollback.

The simulated workstation rejects writable input mounts. Six candidate cases
expect the CLI's unrecognized option error until T057 introduces the mode.
They then exercise budget and identity failures, active-writer isolation,
packaging, pair restart and dependency revalidation. The legacy wrapper runs
through its existing stopped-source workflow. No HIP work was requested.

## T050 · Recovery timing before optimization

On a disposable copy, set `OEIS_RECOVERY_STUDY=1` and inspect
`coordinator_timing.recovery_study` in progress reports. The study enables phase
timing and synchronizes each HIP optimizer step for measurement. Normal runs
omit that fence. The CLI starts its clock at entry. A parent process can pass
its monotonic launch timestamp to `Run(started=...)` to include interpreter
startup. Record cache preparation separately.

`launch_to_update_ns` ends at the first completed optimizer step. First-use
intervals include draws, inputs, computation, dispatch and optional donor and
stateful reads when exercised. The per-row activation breakdown accumulates
exclusive seconds. `stage_union_ns` counts overlapping startup, first-use and
save intervals once. The trace retains the last 16 saves and counts omissions.
`pause_ns` covers the gap from the previous completed update to the draw that
leads to the next completed update. It includes other work in that gap and
stays null when either endpoint is missing. Consecutive saves can share a
pause. Use `pause_union_ns` and `save_union_ns` separately.

### CPU fixture medians

Each trial opened a fresh private copy of the 1,000-admission fixture from
`assessment.storage_study.fixture`, drew two examples, completed an update,
saved, then drew two and completed a second update. Three trials per condition
rotated the order. The parent clock started before launching each process.
Cold copies used file sync and `POSIX_FADV_DONTNEED`. Warm copies were read in
full. Linux `mincore` confirmed 0 and 1,072 of 1,072 fixture pages resident
respectively before launch. This controls fixture data only. The exhaustive
control used warm files and forced `indices_validated=False` on all 1,000
`qualification.read_record` calls in the test process. Membership, training
rows and six subsequent draws had the same digest across all nine trials.

| Condition | Launch to update (s) | Selection (ms) | Activation (ms) | Index checks (ms) | Save (ms) | Training gap (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold files | 4.435 | 53.5 | 150.0 | 0.039 | 187.9 | 188.6 |
| Warm files | 3.919 | 34.4 | 157.4 | 0.034 | 181.4 | 186.6 |
| Exhaustive index checks | 4.562 | 24.5 | 108.5 | 9.225 | 202.2 | 202.9 |

Other CPU tests ran concurrently. Individual launch times ranged from 3.421
to 5.516 seconds. Treat the numbers as a measurement rehearsal. No speedup
or G52 workstation result can be inferred from these small, shared-CPU runs.

## T051–T052 · Publication and recovery

Ordinary saves flush the history dependency before writing the checksummed
bundle. The membership commit leaves the old head in place. The summary and
head advance together. Conversion keeps G1 private through sealing. Both
paths export optional scoring weights after commit. A missing companion
does not prevent continuation.

Startup holds the writer lock across a consistent read. It validates the
learner, random streams, search, archive and generation-scoped novelty before
pruning or submitting pending work. An invalid head reports its failed check
and triggers an independent attempt at the previous completed generation.
Inspection still checks the requested head strictly. Unsupported formats,
operational interruptions and an invalid predecessor stop recovery.
Injected one-shot allocation failures during bundle loading and optimizer
restoration left both generations and the original RNG state intact.

A successful fallback first saves the rejected archive, retained checkpoint
links and diagnosis under `rejected-*` in the state directory. This rare path
needs space for one SQLite backup. The history remains in place. A failed
preservation attempt stops before pruning. The fault tests cover a failed
backup, unchanged random streams when no candidate succeeds, and readmission
after a missing member or damaged indexed result. The two T047 activation
cases now pass with the expected predecessor draws.

## T053–T054 · Direct recovery compared with exhaustive verification

This historical CPU rehearsal used reduced settings, 10,000 admissions
and three fresh processes per condition. The [routine workload](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#compare-recovery-readers-on-disposable-copies)
now includes matching, donors, 2/16/12 workers and a 32-example update. Trial order
reversed on the second pass. Linux `mincore` confirmed 0 of 2,466 pages
resident for each cold trial and all 2,466 resident for each warm trial.
This covers the private SQLite archive and input checkpoint only. The catalog,
shared libraries and filesystem metadata were outside this control.

| Reader and files | Selection (ms) | Activation (ms) | Launch to first completed update (ms) | Save (ms) | Training gap (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct cold | 68.29 | 388.68 | 3,125.87 | 138.02 | 138.73 |
| Direct warm | 22.39 | 376.57 | 3,042.10 | 128.58 | 129.20 |
| Exhaustive cold | 85.18 | 846.35 | 3,660.13 | 154.69 | 157.10 |
| Exhaustive warm | 32.00 | 816.75 | 3,582.72 | 104.28 | 105.07 |

Each cell is a median. The control (`OEIS_EXHAUSTIVE_RECOVERY=1`) expands
each audit and walks every index list. Direct recovery verifies each audit
digest using the values read in one transaction. It walked three distinct
verdicts and reused 9,997 index checks. Two artificial IDs and this high
degree of sharing favor reuse. The verdict cache clears at a batch boundary
once it reaches 65,536 pairs. A forced eviction test verified that evicted
verdicts get a fresh index check without changing the draws.

The ordered examples, winners, origins, six subsequent draws and learning
RNG had one signature across all twelve trials. Separate tests exercise
ties, donor and stateful evidence, and damage to shared values. Direct warm
saves took longer in this sample. There is no evidence of a consistent save
improvement.

SC-006 remains open. The supplied G52 evidence lacks a complete restartable
checkpoint and archive. Measure both medians against 300 seconds on an intact
G52-sized copy during the combined workstation run (T093). Trial a sealed
training view only if the direct reader misses that target.

## T055 · Allocated growth on one disposable CPU run

A 100-admission fixture advanced from G1 to G2 through 100 submitted identity
expressions and 100 additional retained audits. The first optimizer update
and second retained checkpoint dominate this small interval.

| Store | G1 bytes | G2 bytes | Delta per million submissions | Delta per audit |
| --- | ---: | ---: | ---: | ---: |
| Active | 2,682,880 | 7,467,008 | 47,841,280,000 | 47,841.28 |
| Recomputable tests | 0 | 1,777,664 | 17,776,640,000 | 17,776.64 |
| History | 118,784 | 540,672 | 4,218,880,000 | 4,218.88 |

Allocated blocks grew by 6,983,680 bytes while volume use grew by 6,959,104.
The unexplained −24,576 bytes indicate possible interference. Hard links
count once. Physical extent sharing is uncertain. These normalized deltas
are unsuitable for predicting sustained G52 growth.

## T056 · Cache layout trials

Three passes in alternating order on the CPU fixture. Times are medians in
milliseconds. Peak is sampled scratch allocation in bytes above the intact
cache, including export staging. The concurrent interval includes an optimizer
update, listing and cache reads. Recovery is archive activation through
construction of the CPU run. Replay executes the first training ID.

| Layout | Bytes | Peak | Build | Scan | 32 probes | 32 misses | Concurrent | Recovery | Replay |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Current SQLite | 495616 | 495616 | 7.89 | 1.34 | 0.56 | 0.51 | 54.31 | 196.75 | 796.15 |
| Fingerprint index | 438272 | 438272 | 10.19 | 1.26 | 0.39 | 0.26 | 49.13 | 196.79 | 834.09 |
| Compressed values | 495616 | 495616 | 10.85 | 3.45 | 1.42 | 0.67 | 71.29 | 213.56 | 809.33 |
| Keep half | 249856 | 249856 | 7.44 | 0.70 | 0.52 | 0.39 | 63.13 | 229.99 | 796.78 |
| DuckDB 2.0.1 over Parquet | 45056 | 581632 | 147.70 | 20.77 | 131.87 | 47.45 | 304.37 | 212.41 | 646.60 |

All 15 listing and replay signatures agreed. All complete layouts preserved
104 exact values. Eviction retained 52 with 16 of 32 probe hits. The
fingerprint index was the smallest complete SQLite layout. Keep the current
writer. These offline trials do not establish sustained concurrent insert
safety for a nonunique index or price repeat testing on production misses.
The optional Parquet reader saved space but had higher migration and read
costs. No sealed file was evicted.

## T057–T060 · Candidate handoff rehearsal

The CPU rehearsal covered 22 handoff cases. The simulated device interrupted
the second arm after it advanced its disposable state. One identical command
reused capture, parity and recovery, restarted the pair from identical input
hashes, and finished with zero uploads. Separate damage tests changed a log
and history, then verified revalidation after repair. An unchanged-date
checkpoint edit prevented reuse of a valid copy. A trimmed review retained
its worker counts and local receipt digest. Image, generation,
space, wall and arm refusals produced diagnostics. A 31 MiB local trace
stayed outside the review. On an active WAL the private host copy included
the committed marker and excluded the transaction in progress. The live
tree, shared-memory file and writer lock remained unchanged.

A separate CPU process exercised the actual parity, history and continuation
code on G2. It completed a training update and reopened G3 with model version
one. A CPU worker arm drained the queues, reported handoff counts and
reconciled its submissions with the saved interval. Device availability,
timings and full-size storage remain unverified.
The original split pairs exercised integration on matching clones. The
fixed-stream comparison below supersedes that timing procedure.

## T064–T067 · Study 7 on a fixed CPU stream

The G52 success extracts omit arrival, pending and dispatch information. We
captured 24 CPU proposals with four check workers on nine artificial identity
sequences (128–224 terms, three mismatches at index 31). Eight batches repeated
identity, identity plus zero and identity. This deliberately favors overlap.
The two lanes accepted 72 cross checks from 192 visible hits. The other hits
were pending (27), beyond fan-out (56) or beyond capacity (37). All 24 direct
and 72 cross checks drained in each of three alternating pairs. Exact outcomes,
first failures, rewrite decisions, predictions and five first cross credits
agreed with the uncached control.

| Median or fixed count | Uncached | Shared |
|---|---:|---:|
| Unique indexed requests | 448 | 448 |
| Duplicate executions | 22,636 | 1,200 |
| Hits | 0 | 21,436 |
| Busy check worker-seconds | 8.00 | 1.08 |
| Recipients per busy second | 9.00 | 66.83 |
| New cross IDs per busy second | 0.625 | 4.64 |
| Direct p95 wait, ms | 2,202 | 288 |
| Proposals per second through drain | 8.92 | 75.07 |

Paired gain was 741% against a 4.3% baseline range. Sampled process RSS
medians were both 331 MB. Local receipt flush medians were 33 and 31 ms.
Replay submits recorded opportunities to single-thread worker queues. It
does not model intervening non-admission work or a trainer checkpoint.
Reuse covered 94.7% of duplicate requests, above the 50% grouping trigger.
Keep current bounded reuse and scheduling. A separate low-overlap test
exercised grouping. Production throughput and save guards remain open.

## T068–T070 · Study 8 on matched CPU work

**Decision.** Keep the current workstation split of 2 fast, 16 solver and
12 check workers. No live changes. The G34–52 counter check in study 9
still reconciles to 706 first IDs including ten short solves (SC-008).
Study 7 matched every required recipient. For SC-009, fixed workloads
drained with equal outcome digests and no reported timeout, worker loss,
handler error, missing admission or duplicate credit. The throughput and
delay evidence does not support switching to 2/12/16.

The [CPU command](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#measure-recipient-reuse-and-compare-worker-splits)
uses 30 processes under a four-core CPU quota. Each of three alternating
pairs started from the same artificial publication. Each arm used the same
three streams, waves of up to 96 ordered proposals, one optimizer update per
wave and a single measured save and reopen. Apply results in cursor order
between stages to keep eligibility and fan-out fixed. Direct work has
priority, with a cross opportunity after eight ordinary assignments, four
recipients per probe, two reserved slots and eight outstanding at most.
Throughput includes draining follow-on work. It excludes startup, preparation
and the separately measured checkpoint pause. The first stream includes
cold worker initialization costs.

The 120-proposal pilot used the fixture's original seed 37. Its top-level
CLI seed 4052 was unused for fixture construction. That argument now sets
the fixture seed. The 480-proposal confirmation used 4052. The two sizes
are separate panels. Solver-heavy, check-heavy and mixed streams send
7/8, 1/8 and 4/8 of proposals to nonlinear fitting, respectively.

| Proposals per stream | Workload | 2/16/12 per s | 2/12/16 per s | Median paired gain | Baseline range | Direct p95 ms, base → candidate |
|---:|---|---:|---:|---:|---:|---:|
| 120 | Solver-heavy | 54.41 | 63.33 | +20.0% | 6.5% | 11.3 → 16.7 |
| 120 | Check-heavy | 218.28 | 338.09 | +59.8% | 109.1% | 97.9 → 62.1 |
| 120 | Mixed | 324.96 | 482.04 | +48.3% | 84.6% | 42.3 → 40.8 |
| 480 | Solver-heavy | 142.95 | 155.93 | +7.4% | 33.1% | 15.1 → 16.9 |
| 480 | Check-heavy | 554.19 | 591.50 | +3.4% | 34.1% | 73.3 → 68.8 |
| 480 | Mixed | 506.03 | 620.61 | +30.7% | 13.0% | 47.6 → 38.4 |

Only the longer mixed panel passed all [paired limits](contracts/measurements.md#timing-and-acceptance).
The median save pause for the larger panel fell from 81.4 to 73.9 ms.
Median sampled aggregate peak RSS was about 1.96 versus 1.85 GB. Each larger
arm covered 1,440 submissions, 720 solver fits, 720 direct admissions and
seven cross checks. Each smaller arm covered 360 submissions, 180 solver
fits, 180 direct admissions and two cross checks. All 12 copies reopened.

There were no differing guarded winners or three-minute runs of sustained
congestion. No adaptive simulation was justified on these measurements.
Synthetic tests cover the conditional projection, cooldown, idle and
startup charges, scale-down and saturation refusal. The simulated cost
uses total observed arm startup as a conservative charge per added worker.
The artificial publication, repeated exact controls and coordinator barriers
limit inference about free-running workloads. The existing joint candidate
command carries the device confirmation and the same failure checks.
No HIP command or upload was used for this CPU work.

## T071–T080 · Studies 10 and 12 · G52 rankings

Run the [ranking command](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#3-check-the-g52-inputs) on the verified
15 program parts and catalog extract. It takes about three minutes on this CPU.
The separate SQL selection rejoins the entry, count and ordered index hash
and compares every ordered entry, program and audit key with the Python selection.
The public CLI tests also compare both output shapes with the original catalog
and event tables on a small state, including tied scores and limits.

| G52 observation | Count |
|---|---:|
| Full matches, possible extensions, qualified IDs | 7,014 / 6,325 / 5,086 |
| Strongest qualified tier, shortest first | 72 / 1,233 / 3,781 |
| Extract metadata known, unknown, conflicting | 7,004 / 25 / 0 |
| Distinct IDs with recomputed or summary-only magnitude | 2,310 / 127 |
| Audits with recomputed, summary-only or unavailable magnitude | 1,379,791 / 27,783 / 1,714,604 |
| Long qualified IDs with aligned magnitude, including full arrays | 140 of 3,781, including 46 arrays |
| Long qualified, known without easy, ratio ≥ 1 | 2 IDs, 217 distinct bound programs |

All 1,407,574 scored events used a reconstructed structure and ordered
assignment under `oeis-writer-bits/v1`. The extract contains 7,029 metadata
records, including 15 outside the full-match export. Both independent rankings
agreed on all supporting keys. A184628 has only a summary for its 10,000
matched terms and 120 visible array values. A265081 has all 1,001 terms.
No full-inventory coverage estimate follows from this selection.

### Study 10 · Length and controls

Use the shared observation order and index schedule. Each control pays two
selector bits. A signed term costs one sign bit and gamma of its magnitude
plus one. The constant code transmits the first value and deviations. The
affine code transmits that value, the initial slope and subsequent residuals.
The difference code pays two order bits, the initial difference column and
all subsequent innovations at the cheapest order from one to three.

For each ID use its best ratio witness, selected retrospectively. Compare
equal prefixes only where the complete aligned array is available. Growth
is the change in log₂(|value| + 2) per step between endpoints. Fast growth
starts at 0.25 bits per step. Repeated means at least half the terms duplicate
a previous value. Positive median gains below favor the program. A prefix
comparison still uses a program selected on the whole published match.

| Prefix and stratum | IDs | Proxy savings | vs constant | vs affine | vs differences |
|---|---:|---:|---:|---:|---:|
| 20, fast, fewer repeats | 1,109 | 151.0 | 480 | 446 | 342 |
| 20, slow, fewer repeats | 324 | 15.6 | 112 | 6 | −8 |
| 20, slow, repeated | 309 | −90.3 | −44 | 16 | −48 |
| 1,000, fast, fewer repeats | 5 | 500,313.9 | 1,000,814 | 1,000,818 | 996,832 |
| 1,000, slow, fewer repeats | 40 | 20,584.3 | 42,246 | 41,938 | 1,965 |

A083462 and A275611 both cost 204 program bits. Their four and nine terms
yield magnitude proxies of 10.6 and 655.0 bits respectively. The best
controls cost 20 and 1,320 bits. Growth makes a large difference even at
short lengths. A004947 costs 54 bits versus an 86-bit affine control. Its
34 supplied terms cannot test the reported divergence from 322n at 161.
The report includes A004947–A004974 individually. No matching audit was
supplied for A004950, A004956–A004963, A004965, A004966, A004968 or A004970.

**Decision for study 10.** Keep both scores as descriptive filters. Predictive
lift remains open with zero independent observations. The full-match extract
selects on success. New independent families with prefix-only training and
selection or forecasts recorded before publication could change this decision.

**Decision for study 12.** Keep the exact keyword filters on the checked data.
Full inventory coverage remains open until a revision-matched catalog is
available. Adding `--catalog` checks the entire keyword inventory independently
and repeats the audit join with pinned keywords. Magnitudes in this study
still refer to the supplied extract. Live listings authenticate the terms
directly from the selected publication's catalog.

## T083–T087 · Frozen writer study design

The [later paired feature measurements](encoder-sensitivity.md) extend
this qualification pilot to G84. The 5,066-ID exchange panel tests
predictions on fixed targets. The pilot below tests generated programs.

Use the G52 model and guest with panel seeds 4052 and 4053. Freeze the shortest
sampled representative per ID, ties by audit ID. Require byte-exact b-file
recovery against the archived SHA-256 and the same prompt and signed indices.
Each ID receives one 16-token draw and one 32-token draw per arm and seed.
These fixed budgets describe a controlled workload. They differ from the
live distribution. Reverse arm order for the second seed. Keep the original
visible terms for fitting. Score each fitted structure at its own assignment
and use no edits, simplifications or cross-entry credit.

The primary outcome is whether an ID has at least one independently qualified
solution. Report visible consecutive matches as a fraction of the prompt per
draw, charging unsuccessful fits zero, and teacher-forced next-token accuracy
separately. Compare paired rates within each family, weighting families equally.
Use 2,000 paired family bootstrap samples per contrast and seed with two-sided
95% intervals. Require six or more families and intervals entirely on the
same side of zero on both seeds before flagging a repeatable difference.
Below six families, even unanimous wins cannot pass a two-sided 5% sign test.
These are exploratory comparisons across related masks. Make no automatic
recommendation to retrain.

Group this sample conservatively by constant through quartic differences
of the final twelve visible values, pooling other cases. This measures visible
similarity and cannot certify independence. Treat G34 as the exposure boundary.
Match shortened to unchanged targets without replacement, in entry order,
within exposure, visible length and budgets, with at most three bits of
difference in peak visible size and eight tokens in original target length.
Prefer the same family, then nearest scale and difficulty. Keep unmatched
cases for the main comparison.

### G52 CPU run

The [encoder command](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#run-g52-encoder-masks-on-cpu) at `74cfb527`
completed in 357 seconds. Of 45 IDs with sampled training representatives, 25
had recoverable sources. For a truncated projection with a low-order difference
tail we tried the corresponding plain-text expansion and zero through eight
trailing newlines. Only an exact match to the original b-file SHA-256 from the
saved audit could enter the temporary catalog. The native reader rechecked
the source, prompt and indices. No generated candidate entered this preparation.

All 25 IDs have positive training membership by G34. The visible families
comprise one constant, 11 linear, 12 quadratic and one cubic tail. This is a
selected retention workload. It contains 17 shortened, seven unchanged and
one other target. Five shortened targets had matched controls. Acquisition,
unseen-family and uncertain-history cells lack observations. Missing sources
and the choice of training examples limit any extrapolation.

Each row below shows two seed panels of 50 draws each. The first two columns
count distinct IDs solved out of 25. The prefix columns give mean consecutive
visible agreement across all draws. The final column uses the fixed reference
target and is independent of sampling.

| Mask | IDs 4052 | IDs 4053 | Prefix 4052 | Prefix 4053 | Teacher-forced accuracy |
|---|---:|---:|---:|---:|---:|
| Intact | 7 | 5 | 24.7% | 18.1% | 72.1% |
| Index chunks | 5 | 5 | 19.2% | 15.6% | 68.0% |
| Value chunks | 8 | 7 | 27.1% | 20.0% | 72.5% |
| Delta chunks | 4 | 4 | 14.2% | 14.2% | 69.7% |
| Signs | 5 | 6 | 19.2% | 20.2% | 68.7% |
| Sizes | 2 | 2 | 5.4% | 6.2% | 68.0% |
| Magnitude | 11 | 5 | 27.0% | 17.4% | 70.6% |
| Numerical differences | 5 | 3 | 15.3% | 7.7% | 66.7% |
| Residue phases | 18 | 17 | 52.1% | 44.0% | 62.0% |
| Valuations | 10 | 6 | 28.7% | 18.8% | 64.6% |
| Sequence position | 12 | 12 | 30.1% | 34.0% | 55.4% |
| All three chunks | 5 | 7 | 17.4% | 17.7% | 65.9% |
| Signs and sizes | 2 | 5 | 8.3% | 11.9% | 67.2% |
| Chunks, signs and sizes | 4 | 6 | 9.4% | 14.9% | 65.9% |
| Magnitude, signs and sizes | 4 | 1 | 9.3% | 3.3% | 63.5% |
| Delta chunks and differences | 2 | 2 | 5.2% | 6.8% | 68.2% |
| Residues and valuations | 16 | 15 | 46.0% | 48.0% | 59.4% |
| Index chunks and position | 13 | 14 | 38.0% | 42.1% | 54.9% |

Of 1,800 attempts, 438 fits were inconsistent, 15 unsupported and one
resource-limited. The native checker ran on the other 1,346 fitted programs.
It found 354 qualifying draws, 974 mismatches, 17 invalid operations and one
fuel exhaustion. Repeated solutions earn one ID per arm and seed. Intact
teacher forcing got 385 of 534 tokens correct.

### Paired family comparisons

The repeat at `31b9e64d` completed in 349 seconds with the same frozen
panel. All 1,800 proposals, fit outcomes, assignments and qualification
outcomes matched. This is a replay of the two seeds and contributes no
additional independent observations. Elapsed times include competing CPU
work and are descriptive only.

Report intact minus masked solution rates in percentage points. Averaging by
family gives each singleton group the same weight as the 12 quadratic cases.
The wide intervals reflect how sensitive these differences are to the panel.

| Mask | Seed 4052, difference [95% interval] | Seed 4053, difference [95% interval] |
|---|---:|---:|
| Residue phases | −23.1 [−62.5, 0.0] | −25.9 [−86.4, 60.4] |
| Residues and valuations | −19.1 [−43.7, 0.0] | −21.8 [−85.4, 63.6] |
| Sequence position | −10.6 [−25.0, 0.0] | −15.3 [−81.2, 65.9] |
| Sizes | 11.2 [0.0, 27.3] | 29.4 [2.3, 77.1] |
| Delta chunks and differences | 34.1 [0.0, 75.0] | 29.4 [2.3, 77.1] |

**Study 11 remains open.** The residue mask produced 11 and 9 solutions among
12 quadratic IDs, versus 1 and 2 intact. It also reduced token accuracy by
10.1 percentage points. The two objectives can move in opposite directions.
All arms fall short of the six-family minimum. A broader panel with independent
families and authenticated terms would help determine whether the observed
effect extends beyond this selected workload. Retain the training inputs.

**Study 9 adaptation remains open.** On the five matched pairs the intact
writer solved two shortened and one unchanged ID on the first seed and one
of each on the second. There is no earlier assessment of those pairs. The
verified G34 receipt identifies model 11,067,695 but the earlier weights are
absent. Loading G52 against that receipt failed as required. Two verified
fixture checkpoints exercised the comparison path. To measure adaptation,
use the earlier compact model with its saved receipt. To measure generalization
also provide independently documented family membership through G52, including
the history before conversion. No device command or upload was needed.

### T088 — SC-011 panel acceptance

The 19 encoder and exposure tests passed on CPU. The CLI test now exercises all
18 arms on both seeds, including the two fixture budgets (16 and 24), and checks
absent cohorts as null. Removing the opening fixture leaves the same closing
panel hash and paired reliance effects, with null adaptation effects. For G52,
the independent replay check matched 25 IDs × 18 arms × two seeds × budgets
16 and 32. All 100 per-ID, seed and draw keys were distinct and shared across
arms. Every arm has 50 attempts per seed, all retention. Acquisition, unseen,
exposed-relative and unknown cells are unavailable. The four families and
missing G34 weights limit the two studies separately. No training change.

## T089–T091 · Integrated CPU checks

The [CPU workflow](../../.github/workflows/cpu.yml) ran locally with
Python 3.12.14, Rust 1.100.1, Z3 5.4.1.0, CPU PyTorch 2.15 and
`OMP_NUM_THREADS=1`. The [launcher and operator guide](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#workstation-validation)
separate validation, the original stopped-source workflow and authorized
maintenance. The T092 candidate was `007bbe5987b8c52228f2fda9977fa06b6d9829dc`.
[Phase 11](#t132--phase-11-validation) supersedes that handoff.

| Check | Result |
|---|---|
| Cargo workspace and installed CLI | 62 Rust tests passed. The installed CLI listed all seven commands. |
| Compatibility | 111 focused tests passed for launch, monitor, status, both listings, replay, profiling, benchmarks and tracing. A watchdog gap records an unexplained cause even with a complete stack capture. OS, sensor, device and thread records remain available. |
| CPU test coverage | The full run passed 670 tests with two HIP tests deselected. A fresh run of 47 tests across the handoff, storage and rebuild inventory covered the seven new cases added after collection. All 677 CPU tests in the final inventory passed across these runs. |
| Isolated distribution | Built a fresh wheel and installed it in a separate venv. The out-of-tree `python -I` check without `LD_LIBRARY_PATH` verified the exact candidate revision, bundled WASM, large integer execution, start, resume, clean conversion and verification. |
| G52 quickstart | All 19 parts, v4 review, compact model, publication and tensor digest verified. The historical guest matched `dde6818c…cadc6`. Inventory, windows, replay and ranking ran at `89b32aa9`. Replay again counted 574 rejections, 256 dual exhaustions and eight reference-free interruptions. The saved window still has 706 new IDs. All ranking data matched the prior table, including audit keys and coverage. |
| Interruption and repair | The CPU shim interrupted the second arm. One identical repeat reused valid capture, parity and recovery receipts and restarted both arms on the original pin. A damaged log and lineage triggered revalidation in separate fault tests. No intermediate uploads. |
| Performance | The pinned wheel repeated the recovery and fixed-recipient trials separately after the suite. All 12 recovery signatures agreed and the six recipient arms had no outcome differences. See timings below. |

The 10,000-admission fixture returned these medians in seconds, with three
verified trials per cell. The direct reader reached an update sooner in both
cache conditions. The longer direct warm pause prevents a save improvement
claim. Variation from the [earlier fixture](#t053t054--direct-recovery-compared-with-exhaustive-verification)
is another reason to use matched work on the target machine.

| Path | Start to update | Save | Update gap |
|---|---:|---:|---:|
| Direct cold | 6.189 | 0.195 | 0.203 |
| Exhaustive cold | 6.526 | 0.307 | 0.308 |
| Direct warm | 5.342 | 0.337 | 0.358 |
| Exhaustive warm | 5.890 | 0.084 | 0.086 |

On the [same high-overlap fixture](#t064t067--study-7-on-a-fixed-cpu-stream),
median proposals per second through drain were 3.20 uncached and 34.47
shared. Each arm used 24 direct proposals and 72 required recipients.
Reuse again covered 94.7% of duplicate executions. The isolated comparison
cleared the fixture guards. This does not establish device throughput.

The CPU run used prepared dependencies. Refreshing the editable installation
at `f07b0176` and rerunning the seven new tests also passed. Optional NumPy was absent. Cargo
reported unused catalog members. The G52 compact evidence cannot supply the
entire catalog, training database, G34 weights or hardware timings.

## T092–T093 · SC-013 workstation handoff

This section records the original CPU handoff. The [later workstation
return](workstation-results.md) completed T093 with two retries.

The original T092 launcher ran from a disposable
checkout with the candidate wheel. The CPU shim translated the Podman mounts,
substituted CPU for HIP and checked the installed revision. It ran the actual
scripts on 30 fixture events, with the lineage moved to an earlier-history
root. No GPU or Podman image was used here.

| Final CPU rehearsal | Observed |
|---|---|
| Operator effort | One launcher invocation, zero retries, zero uploads. 13 numbered phases in 549.9 s under concurrent CPU checks. 149 progress lines included 18 periodic heartbeats. |
| Inputs | All ten source, history and catalog files retained their SHA-256 digests and no new files appeared in those inputs. The earlier mount resolved 30/30 origins. |
| Recovery and storage | All 12 cold/warm recovery trials verified residency and agreed on one training signature. Each measured save and update pauses. The 12 SQLite trials agreed on replay and listings for 120 legacy v1 and one current v2 cache row. |
| Matched work | Three alternating pairs, six fresh clones, 480 proposals per stream. All 8,640 submissions drained with one matched work digest and no pool failures. The progress monitor read the summary. No split won consistently. |
| Continuation | One optimizer update advanced model 0 to 1. The disposable G2 save reopened. Peak sampled output allocation was 8,515,584 bytes. No selection changed. |
| Return | One 67,491-byte `review.zip`, SHA-256 `f8ac4cdf44b84d3c89d0130a4a0e750bbfb19cb597d4553d84c38c9a8a6e6a96`. ZIP integrity passed. Its sole member matched the local `summary.json` byte for byte. |

A separate development rehearsal took one extra local invocation after an
old-format cache exposed an incompatible checksum assumption. The repaired
scan compared opaque bytes without creating any training hits. The pinned
run above started fresh. All local studies required zero HIP commands and
zero uploads.

**T093 was pending at this point.** This environment lacks a ROCm device and the
workstation's complete archive. The [single host command](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#workstation-validation)
uses 240 seconds per measured arm, a 36-hour overall budget and 256 GiB
of sampled extra files. The host run and its review are still required.
Count retries and explain them. Return only the final review ZIP. Require
verified cold and warm medians, exhaustive fallback timings, save gaps,
matched work, resource guards, allocated growth and actual HIP continuation.
A failed or deferred result cannot clear this check. No authorization to
switch is implied.

## T094 · Decisions by study and release

### SC-012 · Twelve studies

Decisions apply to the workload in the linked measurements. No study changes a
live process, authorizes maintenance or reduces comparison coverage.

| Study | Decision and evidence | What could change the decision |
|---|---|---|
| 1 · [Rewrite safety](#t019t021--full-comparison-and-independent-qualification) | **Change** loop operand ordering and local-layout safeguards. All 574 historical rejections reproduced. Keep the independently qualified original on rejection or inconclusive comparison. | Use full published windows from authenticated sources for wider qualification claims. Continue mandatory comparison on the exposed classes. |
| 2 · [Successive rules](#t025t029--successive-rounds-indexed-execution-and-coverage) | **Defer** the five opt-in changes. Liveness shortened held-back examples only. No round earned adoption. | Obtain representative draw weights and disjoint structures. The two consecutive low-gain rounds have not occurred. Independent probes cannot trigger stopping. |
| 3 · [Rebuild](#t044--study-3-on-four-fixed-cpu-cores) | **Open** for production. The advancing fixture verified selective, resumed, repeated and exhaustive outcomes. See [Phase 11](#study-3-remeasurement) for the updated space comparison and held-out estimates. | Price actual arrivals, original mix, catch-up, peak space and final pause with a complete source and retained histories. Do not extrapolate fixture budgets to a switch. |
| 4 · [Comparison rate](#t025t029--successive-rounds-indexed-execution-and-coverage) | **Keep 100%**. No rate cleared observed variation. Historical 10% and 25% trials each missed 14 rejections, including both eligible A000004 fallbacks. | Neither full production trust nor material end-to-end savings were established. No rate exception was triggered or authorized. |
| 5 · [Recovery](#t053t054--direct-recovery-compared-with-exhaustive-verification) | **Open** for HIP. The direct reader shortened time to an update with identical training signatures on the reduced CPU workload. Save improvement was inconsistent. | Verify both routine medians, fallback, save and update gaps at scale. Trial a sealed training view only if the direct reader misses 300 s. Missing cache verification leaves the trigger unknown. |
| 6 · [Storage](#t056--cache-layout-trials) | **Keep** current SQLite writer and all required history. The smaller index saved space on the fixture. Parquet cost more to produce and query. Eviction lost hits. | Require sustained write, miss, migration, recovery and replay evidence before any layout change. The sampled workstation comparison cannot establish whole-store savings. |
| 7 · [Recipients](#t064t067--study-7-on-a-fixed-cpu-stream) | **Keep** bounded exact reuse and existing admission limits. It removed 94.7% of repeated executions in the high-overlap replay with equal results. | Coverage exceeded the 50% grouping trigger. Grouping was exercised only in low-overlap tests. Confirm production throughput and direct delay on representative work. |
| 8 · [Workers](#t068t070--study-8-on-matched-cpu-work) | **Keep** 2/16/12. Only the longer mixed CPU stream cleared all guards. | Check the three matched device pairs. There were no differing guarded winners with sustained congestion. Adaptive allocation and scale-down trials were not triggered. |
| 9 · [Throughput](#t003t010--study-9-throughput-baseline) and [adaptation](#paired-family-comparisons) | **Keep** reconciled first-event counters. **Open** on adaptation. G34→52 contributed 706 IDs in 66,490,692 proposals. | G34 has a receipt but no verified weights. Need a comparable earlier model, paired cohorts and exposure history for generalization. Discovery counts are descriptive. |
| 10 · [Compression](#study-10--length-and-controls) | **Keep** descriptive savings and ratio. **Open** on prediction. The retrospective selection supplies zero independent outcomes. | Require untouched suffixes or dated forecasts, independent families and a paired advantage over each costed control. |
| 11 · [Input reliance](#t088--sc-011-panel-acceptance) | **Open** beyond the retention sample. Masking residues raised solved IDs on both seeds while lowering token accuracy. Four broad families fall below six. | Broaden verified families and exposure cohorts. No repeatable effect meeting the stated test, so no retraining study was triggered. |
| 12 · [Keywords](#t071t080--studies-10-and-12--g52-rankings) | **Keep** exact filters. The independent join agreed, including A184628 and A265081. Of 7,029 metadata records, 25 were unknown and none conflicted. | A complete revision-matched catalog is required for an inventory-wide coverage claim. |

### Independent release decisions

| Deliverable | Disposition |
|---|---|
| Rewrite safety · SC-001–003 | Retain the guarded path at full coverage for the checked rules. Further simplification, rate reductions and broad historical requalification remain separate decisions. |
| Requalification · SC-004–005, SC-007 | The disposable fixture passed correctness and interruption checks. Withhold a production rebuild or switch until the reference round and operating budgets are verified. |
| Save and recovery · SC-006–007 | The fault tests support the CPU reader. Release-scale recovery awaits T093. Keep the current retention policy. |
| Throughput · SC-008–009 | Saved counts reconcile. Retain the fixed split and withhold a device speedup claim until matched work clears throughput and latency, resource and failure guards. |
| Listings · SC-010–011 | The two query shapes, extract counts, independent joins and score round trips support the listing feature. Predictive lift and wider catalog coverage remain open. |

**Independence check.** G34 weights were absent during both recovery
rehearsals. The recovery verdict test holds the direct cold median at 150 s.
A synthetic warm median of 299.999 s meets the timing target, 300 s misses
it and a missing warm median yields `unmeasured`, even with a fast exhaustive
warm control. None of these outcomes uses an encoder checkpoint.

With a verified end-to-end recovery gain, both routine medians below 300 s,
acceptable saves, SC-007 fault parity and SC-013 device evidence, the reader
can ship while study 9 adaptation stays open. Removing the verified warm
result would withhold that release. The CPU fixture does not clear the workstation gate.

**SC-014.** The [advancing test](#t046--advancing-archive-rehearsal) and
[selection tests](#t045--authorized-launch-selection) cover the G3 oracle,
one clone update, save and reopen, later publication, unrelated run, failed
continuation, expired pause and rollback. A new save prevents stale rollback.
No live switch was attempted or authorized.

## T112 · Cost before rewrite selection

For each proposed switch the study now ranks surviving evaluation patterns by
removable tokens, then aggregate baseline comparison and qualification seconds
for the affected origins, then frequency and rule name. The per-origin cost
is the median of three evaluation passes before selection. A matching syntax
without a firing native trace is a possible guard case. The study reports
missing forms and overlapping baseline fallbacks separately. Only the chosen
arm is measured against the frozen held-back split.

The [two A000004 origins](#t025t029--successive-rounds-indexed-execution-and-coverage)
at seed 4052 still give 1,024 evaluation tokens on all five switches. None
of the five forms survived in the evaluation baseline, so each had zero
applicable cost. Loop liveness again reduced the held-back total from 6,912
to 2,816. Keep all five opt-in. This repeat checks the earlier finding using
the same split and supplies no new independent support for adoption.

## T109 · Phase 10 validation

The Phase 10 launcher selected `fe2badf876d7f2903ff7601c377dfcbf56164055`.
The [Phase 11 validation](#t132--phase-11-validation) supersedes that candidate.

### Findings and compatibility

The six critical findings exposed gaps in the earlier recovery and admission
checks. They do not change the historical G52 counts. A completed row must
now match its pinned source and evaluator before reuse. A result observed
across a source change remains diagnostic until a stable retry, even if
the observed original matched. Withdrawal requires a separate full-coverage
rebuild and applies to subsequent direct and cross-target work. Clean
conversion preserves first-ever credit and incoming evidence separately
from the current eligible set.

New checkpoints bind admission order, loop witnesses and unfinished probes.
Older checkpoints cannot prove an order or a probe state they never recorded.
For those saves, verify the available archive, adopt its existing event
order, reconstruct missing probes and seal the result at the next save.
Pre-qualification archives have no audit table. The migration tests exercise
that path separately. Exact next-draw parity applies to the bound saves.

Integration checks exposed two compatibility bugs. Legacy loading
tried to open an absent audit table, and copying each incoming audit into
the active forensic rewrite split identical compact events. Retaining the
per-attempt evidence alongside the current verdict preserves deduplication
and keeps the published rewrite identical to the ledger’s current rewrite. Two
older assertions also needed updating. The forced large-report path now
compares every streamed row, and the moving-source test checks both the
withheld observation and the stable retry.

### CPU rehearsal on disposable copies

The installed wheel ran the real launcher stages through a local adapter
that translated the Podman mounts and used CPU execution. This measures a
30-event fixture on a shared machine. It does not measure ROCm, image build
time or full-archive performance.

| Check | Result |
|---|---|
| Operator effort | One launcher invocation, no retries, no uploads. The 13 stages took 420.1 s. Of 145 progress records, 14 were timed heartbeats. Two earlier local rehearsals were stopped when integration checks exposed defects in superseded revisions. No HIP commands or uploads were needed for the research. |
| Source and storage | All ten input files retained their hashes, with no new input files. The earlier mount resolved 30/30 origins. All 12 SQLite trials agreed on one evidence digest with 120 legacy v1 cache records and one current v2 record. Keep the existing storage layout. |
| Recovery | Across 12 starts, the cache check found zero of 357 pages resident for every cold start and all 357 resident for every warm start. All training signatures agreed. |
| Worker trials | Alternating order, three pairs and one work digest. Each arm drained three streams of 480 proposals. All 8,640 submissions completed, with zero pending and no pool failures. |
| Continuation | One optimizer update advanced model 0 to 1. The disposable G2 save reopened. Parity and continuation used the 12 ordered defaults from `typed-rewrite/v4`. No live selection changed. |
| Limits and return | A 240 s limit per arm, 36 hours overall and 256 GiB additional output plus separate image space. Peak sampled output was 8,523,776 bytes. The single 68,733-byte review ZIP passed integrity checks. Its only member matched the summary byte for byte. |

The medians below were recomputed from the three verified trials per row.
Times are in seconds. Save time and training pause can overlap.

| Reader and cache | Launch to first update | Save | Training pause |
|---|---:|---:|---:|
| Direct cold | 8.565 | 0.577 | 0.597 |
| Exhaustive cold | 10.397 | 0.436 | 0.455 |
| Direct warm | 9.384 | 0.402 | 0.407 |
| Exhaustive warm | 8.338 | 0.237 | 0.247 |

Direct recovery was faster cold and slower warm. Keep the recovery decision
open for T093. Both routine medians on the workstation must clear the 300 s
target with acceptable saves, fault parity and an end-to-end gain. The
missing G34 model only affects the adaptation study.

| Workload | Median proposals/s at 2/16/12 | Median proposals/s at 2/12/16 | Paired gain |
|---|---:|---:|---:|
| Check-heavy | 209.81 | 209.23 | −7.9% |
| Mixed | 175.59 | 201.96 | +21.4% |
| Solver-heavy | 64.20 | 55.81 | −17.9% |

The splits list fast, solver and check workers. Paired gains use each
matched pair before taking the median. Even the mixed improvement fell
short of baseline variation and breached direct-delay and save-pause
limits. Keep 2/16/12. No allocation simulation was triggered.

### Checks before handoff

The [CPU workflow](../../.github/workflows/cpu.yml) passed all 62 Rust tests
and all 719 selected Python tests. The four disjoint Python groups matched
the complete collected list exactly once, with two HIP tests deselected.
The CLI help and isolated wheel checks passed outside the training state.
The isolated environment loaded the expected native revision without
`LD_LIBRARY_PATH`. Clean conversion took 3.838 s and recovery 3.589 s on
the installed-wheel fixture. These are separate from the 30-event trials.
The prepared environment lacked optional NumPy and Cargo reported unused
catalog members.

The G52 inventory, saved windows, rejection replay and ranking results agree
with the earlier studies excluding run metadata. The 19 input parts, review,
model publication and compact tensor digest were verified before the studies.
G34–52 still adds 706 qualified IDs, including ten short ones, in 66,490,692
proposals and 702,911 updates. All 574 observed rejection events across
494 pairs and 277 IDs reproduced the prior outcomes. The eight interrupted
events without history remain separate. The ranking study again found
7,014 full matches, 6,325 possible extensions and 5,086 qualified IDs.
A184628 and A265081 remain the only qualifying long, non-easy results
among the 140 with aligned magnitudes. The [rewrite repeat](#t112--cost-before-rewrite-selection)
supports keeping all five optional rules off by default and retaining
100% comparison coverage.

In the separate interruption test, two wrapper invocations and zero uploads
were enough to resume an interrupted pair. The wrapper reused the completed
parity and recovery checks and ran the entire pair again. Other cases
repaired the history, changed raw catalog bytes without changing timestamps,
changed a WAL-backed row and reordered cache mounts. Only dependent stages
lost their receipts. Candidate mode rejected rule overrides before writing
stage receipts. A 70 s timeout across a minute boundary charged 60 s and 10 s
to the corresponding windows and one failure overall.

The separate [high-overlap fixture](#t064t067--study-7-on-a-fixed-cpu-stream)
repeated 24 proposals and 72 required recipients per arm with no outcome
differences. Median throughput through drain was 4.17 proposals/s uncached
and 35.91 with sharing. Reuse covered 94.7% of duplicate executions and
cleared the fixture limits. Confirm this gain during training before a
throughput release.

The [other study decisions](#t094--decisions-by-study-and-release) remain
independent. Listing parity supports the reporting changes. It gives no new
evidence of predictive lift. The matched trials leave device throughput and
recovery open. **T093 still requires an idle workstation**, the complete
archive, a HIP continuation and review of the timings and resource guards.
Use one operator command and return only the final `review.zip` (at most
30 MiB). Record the reason for any retry. No live switch is authorized.

## T132 · Phase 11 validation

The [launcher](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/scripts/validate-004-hip.sh) selects
`7d121e229c7ccf4ea667000979852caf0438233e`. This supersedes T109. The
[operator guide](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#workstation-validation) describes the single
idle-window command. **T093 was open at this point.** This round used no HIP commands or
uploads and changed no live selection. Device recovery, device throughput
and maintenance approval remain separate decisions.

### CPU verification

The [CPU workflow](../../.github/workflows/cpu.yml) ran locally on Linux
with Python 3.12.14, Torch 2.15.0+cpu, Rust 1.100.1 and Z3 5.4.1.0.
`cargo test --locked --workspace` passed 62 tests. After
`python -m pip install -e '.[test]'`, the CLI help and native revision
checks passed. With `OMP_NUM_THREADS=1`, all 755 cases selected by
`python -m pytest -q -m 'not hip'` passed. The JUnit IDs across five
disjoint groups matched the collected IDs exactly once. Two device tests
were deselected. The isolated CPU wheel test ran outside the checkout
without `LD_LIBRARY_PATH` and reported 3.749 s for conversion and 3.338 s
for recovery. Cargo reported unused catalog members and Torch reported
missing optional NumPy.

The four pause tests ran before the other groups. On a busy CPU, the
one-second deadline could expire before reaching the deliberately slow
clone. The original deadline passed with the competing jobs stopped. The
final tests require each injected delay to be reached, both locks released
and the original selection unchanged. The one-second tests cover the
interval before the writer lock, the same-head check and clone validation.
The delta test allows five seconds for a real advance to reach repacking.
All four deadlines run from before launcher exclusion.

| Fault or control | Verified behavior |
|---|---|
| Incomplete compact events, missing group markers and corrupt cursors | Raw event keys expose broken references. A resume reconstructs affected groups or rejects a broken cursor. Stable final results agree with exhaustive evaluation. |
| Catalog changes between batches, intervals and during clone validation | Reject drift before selection and allow a stable retry. The stopped writer and launcher remain locked through the final checks. The pause includes same-head checks and delta repacking. |
| Unavailable or mislabeled image | Verify the digest and full image revision before selection or rollback. A selected start follows the locked revision. An ordinary start still checks the checkout revision. |
| Equal-size overwrite of a checkpoint and template substitution | Deserialize the verified private snapshot. Hashing and copying use 1 MiB blocks, with an 8 MiB spool threshold and scratch space for a full larger bundle. Check template identities through the selected generation. Old count-only saves gain a membership commitment on the next save. Earlier identities cannot be retroactively proved. |
| Stopped worker, partial reply and handler failure | The transport watchdog allows 300 s for dispatch and progress. Started solver and stateful jobs retain their configured limits. Tests shorten the transport timeout, replace one worker, preserve healthy peers and reopen after saving. A 70 s failing call contributes 60 s and 10 s of service across minute windows. Collection delay stays separate. |
| Withdrawal and cache repair | The export joins each original to current and earlier attempts, preferred source binding and donor. Repeated bad seed hits require one repair, leave the seed intact and survive eviction and reopen. |
| Score and forecast integrity | Changed tiers, missing references and a different legal binding cannot support the old score. Six family names on one forecast no longer establish lift. Six independent positive controls do. G52 supplies no independent forecasts. |

The additional 1,200-original CLI exercise returned exit 1 for a damaged
history. The report accounted for 240 missing
and 240 corrupt references. After repair the
same destination published all 1,200 with zero unresolved. The single-entry
and seeded sample queries streamed 1,080 and
1,100 unique IDs in order. Both checksums matched.
The synthetic 4 KiB detail test stayed below 3 MiB of traced Python
allocations through JSON output at 1,200 and 3,600 rows.

The following measurements use three reads of each warm synthetic
checkpoint. Times are medians on the shared CPU. The memory column is
peak traced Python allocation, excluding native tensor storage. The disk
column is maximum allocated temporary space. The copy is released on
return. A development test exposed a missed final block when the last
write was buffered. Sampling after rewind accounted for the complete
copy on every spilled trial.

| Tensor (MiB) | Copy and verify (ms) | Decode (ms) | Python bytes | Scratch bytes |
|---:|---:|---:|---:|---:|
| 4 | 43.8 | 44.8 | 6,297,448 | 0 |
| 16 | 64.9 | 8.8 | 11,676,223 | 16,781,312 |
| 64 | 393.0 | 99.8 | 11,675,736 | 67,112,960 |

### Study 3 remeasurement

```bash
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 3 python scripts/benchmark-clean-state.py \
  --study "$WORK/phase11" --fixture --sizes 1000 1200 --batch 32 \
  --workers 1 2 4 --repeats 1 --originals 1200 --arrival 58.72
```

The single sweep shared four cores with other checks. Setup took 16.32 s
for the 1,000-original panel and 3.65 s for the 1,200-original panel.
The larger panel used disjoint original structures. All 15 trials
agreed within their panel, including interrupted and resumed runs, a
smaller batch, shared execution and a prior cache. Space is the sum of
measured per-device peaks above the input files. The source and retained
history remained available throughout.

| Originals | Workers | Exhaustive seconds | Exhaustive bytes | Selective seconds | Selective bytes |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 1 | 30.60 | 37,838,848 | 43.25 | 43,700,224 |
| 1,000 | 2 | 39.82 | 36,978,688 | 42.69 | 39,964,672 |
| 1,000 | 4 | 56.48 | 37,847,040 | 56.59 | 40,820,736 |
| 1,200 | 2 | 27.33 | 45,088,768 | 31.82 | 52,318,208 |

Both deployable arms took less than 600 s on this fixture. The lowest measured
peak on the main panel selected **exhaustive with 2 workers**. Including the larger
panel gives a measured minimum rate of 25.11 originals/s and
fixture estimates of 60 s bulk and 56,360,960 extra bytes
with 25% margin. Sampling includes in-flight SQLite sort files, deleted
temporary files and checkpoint snapshots. Short transients can still escape
sampling. A forced spill exceeded a test limit before promotion and the
same work resumed under a larger budget. The measured minimum rate
fell below the G1–52 peak of 58.72 arrivals/s. The shared CPU fixture
cannot establish sustained service for the production workload. No corresponding stopped maintenance measurements were
available. **SC-005 and live pause pricing remain open.**

### Installed-wheel rehearsal

The CPU adapter translated mounts and device selection while running the
launcher and installed wheel against the 30-event fixture. It did not
exercise Podman, ROCm or a full workstation archive. Limits were 240 s
per active arm, 36 hours per invocation and 256 GiB additional output,
excluding image storage.

* A deliberate SIGTERM during the first arm ended attempt one after
  272.1 s. Repeating the same command reused capture, parity,
  history, recovery and storage, then restarted both arms of the interrupted
  pair on fresh clones. The second invocation took 187.8 s.
  Two manual invocations, one retry, zero separate setup commands and
  zero uploads. Both attempts appear in the returned summary.
* All ten source files retained their hashes and no source files were
  added. The history scan resolved all 30 origins. All 12 storage trials
  agreed on one evidence digest. Peak output across both attempts was
  8,716,288 bytes. The 176 progress records included
  15 heartbeats. The single
  69,634-byte ZIP passed integrity and
  byte-for-byte summary checks.
* All 12 recovery starts agreed on training signatures. The visible index
  was prepared separately in 0.068 s and reused.
  This small pool supplied 4 examples per update.
  A separate ten-entry CPU fixture restored pending work and completed
  32-example updates in all four reader and cache combinations.
  The following medians are diagnostic. Each row requires three verified
  trials. Save and pause can overlap.

| Reader and cache | Launch to update (s) | Save (s) | Training pause (s) |
|---|---:|---:|---:|
| direct-cold | 8.259 | 0.505 | 0.527 |
| direct-warm | 13.262 | 0.884 | 0.895 |
| exhaustive-cold | 8.043 | 0.718 | 0.764 |
| exhaustive-warm | 9.251 | 1.124 | 1.124 |

Three alternating worker pairs shared one work digest. Each completed arm
drained three streams of 480 proposals, for 8,640 total across six completed arms.
There were zero pending items and zero worker failures. The continuation
advanced the model by one optimizer update and reopened the next generation.

| Stream | Median proposals/s at 2/16/12 | Median proposals/s at 2/12/16 | Guarded winner |
|---|---:|---:|---|
| check-heavy | 250.61 | 323.29 | none |
| mixed | 216.84 | 260.44 | none |
| solver-heavy | 97.05 | 71.32 | none |

The median paired gains were +56.0% for check-heavy work, −0.3% for
mixed work and −26.5% for solver-heavy work. Pairing each run before
taking the median explains why the mixed result differs from comparing
the two medians directly. Check-heavy variation exceeded the gain,
and both other streams exceeded the direct latency limit. Retain the
default split. The direct recovery reader also showed no time advantage
in this small, contended run. Routine HIP measurements remain necessary.

### Study and release decisions

The [G52 commands](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#reconcile-replay-and-measure-on-cpu)
for `inventory`, `windows`, `replay`, `ranking` and `round` ran with seed 4052,
the historical guest for replay and round, and the selected two-original
panel for round. All 19 parts, the G52 review and the model passed
verification. The [recipient study](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#measure-recipient-reuse-and-compare-worker-splits)
used the 24-probe CPU capture and its matching catalog. The worker
comparison includes only the six completed arms after the interruption. Earlier development runs were discarded after
tests exposed a duplicate active audit, missed buffered bytes and
regressions in launch and template count diagnostics. Only the final
revision contributes to the results here.

| Study | Decision after Phase 11 |
|---|---|
| 1 · Rewrite safety | Retain the safeguards. Replayed all 574 rejections across 494 pairs and 277 IDs. Fuel exhaustion replaced 571 values. Invalid operations replaced three previous fuel exhaustions. Eight interrupted events have no history to replay. |
| 2 · Rules | Keep the 12 default rules. Defer all five optional changes. Only loop liveness changed the token total, from 6,912 to 2,816 on the two selected originals. The panel cannot establish a general gain. |
| 3 · Rebuild | Continue testing on disposable copies. The 1,200-original check constrains the fixture estimate. Production budgets and the stopped interval remain open. |
| 4 · Comparison rate | Keep full checking. The new audit trail and cache repairs give no evidence for reducing the comparison rate. |
| 5 · Recovery | Keep the direct reader on trial. The CPU result is `unmeasured` for SC-006. Require three verified direct HIP trials per cache state at routine settings with both medians below 300 s. |
| 6 · Storage | Keep SQLite and all required history. The storage control included 120 legacy records in a 121-row cache sample. It cannot establish full-store savings. |
| 7 · Recipients | Keep exact reuse and existing scheduling. The six replay trials reported no mismatches and reused 94.7% of duplicate work. The grouping trigger stayed inactive. |
| 8 · Workers | Keep 2/16/12 pending device evidence. The shared CPU comparison returned `keep` and does not establish device throughput. |
| 9 · Throughput | G34–52 again yielded 706 first IDs including ten short ones, 66,490,692 proposals and 702,911 optimizer updates. Use these as historical counts. Adaptation needs a comparable earlier model. |
| 10 · Compression | Keep descriptive scores. G52 supplies zero independent forecasts. No predictive claim. |
| 11 · Input reliance | Retain the [earlier exploratory finding](#t088--sc-011-panel-acceptance). No new families or exposure cohorts were obtained. No retraining trial was triggered. |
| 12 · Keywords | Keep exact filters. The extract still gives 7,014 full matches, 6,325 possible extensions and 5,086 qualified IDs. Of 140 aligned long IDs, only A184628 and A265081 are known to lack `easy`. Inventory-wide coverage remains open. |

The [independent release decisions](#independent-release-decisions) stand.
Keep the live launch selection and training settings unchanged. On the idle
workstation use [one command](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#workstation-validation) and
return only the final `review.zip`. Repeating the command after interruption
uses the same private output directory. A device pass still requires
separate review before any maintenance decision.

## Study 2 · Phase 12 CPU exploration

[Evidence and decisions](simplifier-exploration.md) ·
[Reproduction](experiments/simplifier/README.md) ·
[Full matrix](experiments/simplifier/matrix.csv)

Keep the T132 pin, the current rule set and full comparison. On the small
authenticated panel, the exploratory direct combination reduced held-back
writer tokens by 18.27% for full-match starts and 6.03% for originals at
4,096 proxy draws apiece after fallback and regrouping. No eligible row
was lost on that panel. The same combination introduced 16 new rejections
relative to v4 in separate single-index probes. Bounded term matching
recovered egg's additional structural gains. Do not add a production
dependency. No switch cleared an adoption round. The new Phase 12 work
requires fresh confirmation and leaves T093 independent.

## T137–T158 · Structural scoring and existing guard decisions

The [Phase 12 contract](contracts/measurements.md) now has its own scorer.
The v4 defaults and existing opt-ins retain their exact rule version. A new
opt-in invokes v5 with a whole-target cost check. The historical T112 control
still yields 1,024 → 1,024 and 6,912 → 2,816. A proxy cannot advance the
structural baseline. Cold and warm differential checks include refitting,
interrupted v4 evidence and offline restart under v5.

The new panel excludes all raw and normalized structures in the earlier
7,660-row manifest, including its 711 reserved rows. Seed 4052198 produced
489 different qualified full-match starts across 47 IDs, with 230 evaluation
and 259 confirmation groups. There are 73 branch-stratum starts, 80 loops
(including 16 selected on longer windows), 62 fitted programs and five
repeated-slot examples. Original b-file SHA-256, guest, limits, index-prefix
digest, recovered binding and v4 baseline were checked for each row. Use
`assessment.structural_panel` and `assessment.structural_report` as described
in the quickstart. Complete comparisons and independent qualifications use
the archived full-match start. This is a separate population from original
rewrite history. No live draw receipts or measured stateful pools are in
these exports. Each total uses 4,096 paired proxy draws per split.

| Independent arm | Evaluation | Held back | Shorter rows E / H | New historical first-index rejections | Decision |
|---|---:|---:|---|---:|---|
| v4 defaults | 88,471 | 91,409 | 0 / 0 | — | Retain |
| loop-liveness | 88,359 | 91,034 | 1 / 3 | 0 | Defer pending representative stateful exposure |
| empty-loop | 88,324 | 91,186 | 8 / 18 | 0 | Defer, little margin on common draws |
| empty-branch | 85,366 | 89,153 | 28 / 26 | 0 | Promising on the new if-rich panel, await observed weights |
| typed-default | 84,905 | 88,505 | 25 / 37 | 3 | Keep opt-in, replay the resource losses |
| unrestricted control-literal | 82,570 | 86,841 | 98 / 100 | 12 | Reject unrestricted adoption |
| five v4 opt-ins together | 77,174 | 82,681 | 130 / 154 | 12 | Do not promote |

No arm above lost eligibility, expanded a selected target or required fallback
on these 489 cases. Historical replay separately reproduced all 574 rejections
and 256 shared exhaustions. The single-index candidate probes exclude reserved
rows. The original 38 failing proposals in `simplifier-boundaries.jsonl` include all
16 new failures of the earlier combination. The guard review confirmed existing
back-edge convergence, bound-before-reset semantics, empty-test totality and
all-path default facts. The archived writer tests exercise each with the
strict cost gate. No v4 semantics changed. No accepted baseline or stopping
count advanced.

## T159–T198 · Native structural trials

**Retain v4 and 100% comparison.** No family earned promotion. The
[commands](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#compare-shorter-writer-programs-on-cpu),
[56-row matrix](experiments/simplifier/phase12-cpu.csv) and
[measurement fields](contracts/measurements.md#phase-12-output-files)
cover 28 arms on each fresh split. The [upstream notices](../../THIRD_PARTY_NOTICES.md)
identify the Binaryen passes and experimental egg algorithms, link each
source and include their license texts. These are local CPU results. The
validated T093 handoff and its pin are unchanged.

### What survived full comparison

The fresh data contains 489 archived, already qualified full-match starts.
One loop-stratum example also contains a statement branch. The 16 long-window
loops have a single loop and no `to_control` in the source. They provide
limited evidence for long input-dependent recurrences. No live draw receipts
or measured stateful membership accompanied this export. The first four
legacy switches keep their v4 behavior alone. Selecting a new switch invokes
`typed-rewrite/v5`. All thirteen families start from the same v4 baseline
because no earlier family advanced. Their isolated savings are also their
incremental savings against the last accepted baseline.

Each pair below is evaluation / held back except the history column.
The removal margin is the token count **without** that family minus the
count **with** all thirteen. Negative means adding that rule increased the
sampled cost. Historical counts are new rejections / prior rejections that
became agreement, improvement or identical executable at one index. They
are separate from the complete-window token results.

| Family | Shorter starts | Tokens saved alone | Removal margin | History | Decision |
|---|---:|---:|---:|---:|---|
| `loop-liveness` | 1 / 3 | 112 / 375 | 162 / 385 | 0 / 18 | Defer for observed stateful draws |
| `empty-loop` | 8 / 18 | 147 / 223 | 226 / 235 | 0 / 0 | Defer for more loop exposure |
| `empty-branch` | 28 / 26 | 3,105 / 2,256 | 778 / 993 | 0 / 0 | Defer pending observed weights |
| `typed-default` | 25 / 37 | 3,566 / 2,904 | 2,699 / 2,387 | 3 / 3 | Reject promotion on fuel losses |
| `control-small` | 75 / 75 | 3,794 / 4,474 | 1,613 / 1,682 | 2 / 0 | Reject promotion on fuel losses |
| `range-proof` | 42 / 47 | 6,381 / 5,969 | 2,215 / 1,216 | 3 / 1 | Reject promotion on fuel losses |
| `literal-neutral` | 39 / 39 | 3,173 / 2,952 | 1,900 / 1,909 | 0 / 3 | Defer alone, quarantine interacting rules |
| `cancel-pair` | 5 / 7 | 308 / 510 | 0 / 313 | 1 / 2 | Reject promotion on a loss and overlap |
| `factor-product` | 1 / 4 | 34 / 134 | 0 / −13 | 0 / 0 | Reject for insufficient margin |
| `bounded-terms` | 7 / 11 | 410 / 586 | 160 / 98 | 0 / 2 | Defer for more independent observations |
| `copy-leaf` | 3 / 4 | 212 / 217 | 20 / 286 | 0 / 0 | Defer for limited exposure |
| `redundant-set` | 1 / 1 | 54 / 81 | 51 / 173 | 10 / 4 | Reject promotion on fuel losses |
| `sink-once` | 1 / 0 | 40 / 0 | −146 / 88 | 0 / 0 | Reject for no held gain alone |
| Combined | 150 / 173 | 15,576 / 15,036 | — | 12 / 29 | Reject promotion |

With seed 4052198 and 4,096 paired proxy draws per split, the combination
reduced 88,471 → 72,895 tokens (17.61%) and 91,409 → 76,373 (16.45%).
It merged 20 / 30 eligible starts and kept all eligible IDs and bindings
accounted for. There were 80 / 86 unchanged lengths and zero expanded
events, retries, missing draws or fallbacks. After regrouping, the draw
counts were 2,420 shorter, 1,232 equal and 444 longer on evaluation, and
2,546 shorter, 1,216 equal and 334 longer on confirmation. A changed pool
can select another program for the same entry. This explains why a shorter
event can coexist with a negative removal margin.

The combined arm compared 906,745 / 968,552 ordered inputs and independently
qualified 1,318,643 / 1,407,833 positions. The entire fresh matrix covered
13,692 reviews, 28,103,844 comparison positions and 76,341,328 qualification
positions, counting separate cursors even when execution was shared. No
fresh arm introduced a cost expansion or hit the work bound. The combined
trial declined 66 / 70 speculative literal loads while retaining unrelated
improvements. The separate tests exercise cost ties, expansion and the
ninth-term cutoff. The matrix retains per-rule fired, guarded and absent
counts. A separate consistency pass repeated normalization and reconstructed
the selected bindings from lowered packages on all 7,438 nonreserved starts.
Every second normalization preserved structure and binding with an empty
trace. On the 6,949 older starts, the combination shortened 4,323, tied
2,626 and encountered one additive frontier over eight terms. Per-arm seconds include execution reuse and cannot rank throughput.

### Guards and counterexamples

The [registry](../../crates/oeis-core/src/simplify/mod.rs) documents the
deterministic order. The [writer cases](../../crates/oeis-core/tests/simplifier-writers.jsonl)
retain original IDs, complete structures, bindings, results and slot maps.
The v5 cost gate compares the complete legal encoding after pruning and
renumbering. A tie or increase keeps the preceding legal candidate. Inner
normalization permits 64 iterations and 32 slot-order restarts per structural
trial. Strictly decreasing token cost bounds accepted steps. The literal
stage starts from the best result of the other requested families.

- **Liveness and empty control.** Preserve loop layout, carried reads, the
  pre-reset bound and the observed exit counter. The dead-sibling accumulator
  goes 27 → 23. Empty or zero-trip loops keep a needed or fallible bound
  exactly once. A024000 `8f259dbefc27` goes 12 → 11. Drop an empty branch
  only when its test is total. A000012 `979980303f65` goes 17 → 4.
  A096053 is a counterexample to compacting loop locals. The A000004
  control remains flat on evaluation, so its held gain cannot pass.
- **Defaults and controls.** A default must hold on every incoming edge.
  A000012 `29974460c87e` goes 31 → 4. A144972 at 861 and A032548 at 3,371
  expose setup and fuel risk. Fold only literal control zero increment and
  conversions of integer 0 or 1. A144396 goes 10 → 9. Prove totality and
  checked intervals separately, widening on unknown inputs or overflow.
  A000290 keeps its square at 15 → 6. A024000 keeps an unknown conversion.
  Retain possible eager errors and maximum-control overflow. A112802 at
  956, A122180 at 956 and A304572 at 2,403 block adoption.
- **Literal setup.** Each occurrence has an up-front load, even in a
  skipped arm. Reusing the same numeric value can still add a load.
  Compare the final counts for 0, 1 and each original slot separately.
  A114142 goes 13 → 6. The unrestricted fold loses A284562 at 7,912
  and both 2,100-fuel witnesses. Across the earlier 4,645 / 2,304
  nonreserved starts the restricted fold kept 578 / 264 reductions,
  declined 1,077 / 565 added-load proposals and avoided all six / one
  expansions, including A016813's 13 → 14. All twelve new single-rule
  historical losses disappear in isolation. Interactions remain unsafe.
- **Arithmetic.** Match structural identity at one read version. Never
  infer equality from two identical fitted values. Preserve signs and
  require total operands. A008586 goes 14 → 10. A carried subtraction
  goes 23 → 19 and still updates the accumulator. A221882 at 2,857
  loses fuel. A173267 goes 17 → 15 with bindings 121 and 2. The separate
  48-case product challenge covered both operand orders, sums, differences,
  loop updates and large negative factors on eight signed indices. All
  agreed. At most eight additive leaves may be searched for one elimination.
  A135705 goes 14 → 10 and A158386 goes 14 → 11, keeping both slots.
  The nested difference takes 14 v4 tokens and eight after matching,
  retaining original slots [1, 2], as in the isolated egg experiment.
- **Local values.** Propagate only typed leaves and intersect equal facts
  at joins. Kill destinations, aliases, counters and possible loop writes.
  A189836 goes 17 → 12 retaining p0. Delete a repeated leaf assignment only
  with proof on every path. A162256 goes 32 → 29 with its recurrence intact.
  A361374 at 1,547 and A306720 at 1,233 show why that proof alone is
  insufficient. A100606 `136e2e9c6356` supplies a non-leaf 19 → 14 win
  for an adjacent, single-use, non-self-referential definition outside
  control flow. Preserve shared computations. Explicit sharing costs
  14 versus 10 for the small example and 22 versus 26 for the large one.
  Moving the first slot past another can erase the entire saving after
  five reuses. The strict gate preserves the original order on that tie.

### Original controls, failures and stopping

Replaying the earlier, already inspected 34 / 13 authenticated originals
with the new sampler gave 66,434 → 53,337 and 72,625 → 71,330 proxy
tokens. These controls use seed 4052198 and the current Archive sampler.
Their totals are separate from the original exploratory matrix. Eligibility
was 32 → 33 and 13 → 13. The additional A024000 `a6a7644530dc` is reported
separately from common IDs. It first exhausted fuel at 556. Liveness took
35 → 13 tokens and the combination took 35 → 11, both reaching all 1,001
matches. The unrestricted literal alternative exhausted on both sides at
556, selected the 35-token original and independently matched 556 again.
The restricted rule declined the extra load. On the A000004 control all
thirteen individual evaluation deltas were zero.

Historical replay reproduced 574 rejections and 256 shared exhaustions.
Eight interrupted records still lack reference pairs. The subsequent
diagnostic probed 754 nonreserved historical first indices. V4 rejected
59 and the combination rejected 42. Of the 59, 29 became identical,
agreement or improvement, and 12 **new** losses took their place. Shared
exhaustion counts were 165 and 85. Removing `redundant-set` reduced the
new losses to two. Repeated single-rule deletion found ten combined
failures with a minimal explanation containing `redundant-set`, including
six interactions with `literal-neutral`. The remaining two reduced to
`cancel-pair` and `typed-default`. These subsets reproduce rejection at
the recorded index. A different reduction order may find another cause.

The [frozen failures](../../crates/oeis-core/tests/simplifier-boundaries.jsonl)
contain 47 distinct original/proposal pairs. The 32 newly observed pairs
across singles, combination and removals overlap 23 of the earlier 38.
All 16 losses from exploratory arm 37 remain. At the archived limits each
new loss selects the original in live tests and again from the reopened
cache. Independent qualification includes early mismatches and invalid
operations. The two-fit rebuild test checks one representative, actual
training draws, restart and restoration of both fits after withdrawal.
A v4 verdict cannot satisfy a v5 request. Interrupted comparisons retain
their original version and require retry. No validator or coverage change.

### Cost and disposition

Three alternating CPU pairs used fresh worker processes on one pinned Linux
CPU. Normalization timed five warmed passes over all 489 starts. Full review
used the same 24 starts (first 12 IDs in each split) and empty execution
caches for each arm. The selected row digests agreed across repeats within
each arm. These are small feasibility samples on a shared machine.

| Median | v4 | Thirteen families |
|---|---:|---:|
| Native normalizations/s through Python | 12,775 | 3,538 |
| Reviews/s including comparison and independent qualification | 3.07 | 2.00 |
| Worker peak resident memory, KiB | 69,596 | 74,644 |

Zero accepted rounds and zero consecutive sub-1% advances. Stop for lack of
supported candidates. There is no revised release combination. Keep the
switches available for isolated CPU study and leave every experiment off
by default. A future promotion needs independent groups, the actual
entry/representative draw receipts and stateful pools, and better coverage
of long recurrences, supplements and the missing historical sources.
No additional HIP command is needed for this decision. These measurements
establish no learning, training-rate or sequence-discovery improvement.

Generic branch-tail motion lacks demonstrated independent gains and can
change lazy evaluation. Packing or reordering locals can perturb initialization
and loop fuel. Explicit common-subexpression elimination can cost more in
locals and ordinal tokens than it removes. Binaryen optimizes lowered WASM
without the writer's binding and literal-table contract. Its output stays
outside execution. Bounded typed matching captured the isolated egg
prototype's final gains. The subsequent graph pass had 63 budget stops and
no extra weighted saving. Revisit these exclusions only with new evidence.

## T199–T204 · Post-G84 decisions and short rehearsal

See the [program and fuel comparisons](program-review.md) and the
[two workstation reports](workstation-results.md) for the underlying
measurements, controls and limits.

**T093 completed for the previous all-rules engine.** The returned G84 review
passed with engine `3382cf1a1c0f` and worker benchmark `51a22885dd26`. The
final review recorded three invocations and two retries. A nonstructural
literal in a synthetic worker case and then inconsistent request ordering
required worker-benchmark corrections. Completed work was reused on the
same pin. The host checked 18,223,182 archive events. The 128-case history
panel covered 406,122 comparison positions, with two improvements, two
inconclusive outcomes and no rejected or unchecked proposals.

Direct recovery beat exhaustive activation (cold 4,884 s and warm 4,672 s)
but missed the target. The device continuation save pause was 225.5 s.
Extra allocation peaked at 156.1 GiB. The worker pairs showed no consistent
guarded gain across the mixed, solver-heavy and check-heavy workloads.
The first 100,000 sampled writable cache entries were all v1. That sample
cannot certify every stored key. Keep the previous installation intact.
The earlier handoff measured the previous fuel limit and recovery code.

The completed G84 all-rules review supersedes the earlier enablement decision
for **new** work on this branch. Run all 27 registered switches, including
`strict-cost` and `control-literal`. Compare every changed proposal, retain
the original on rejection or inconclusive comparison and independently qualify
the selected program. A prior withdrawal retains its exact switches.

Use 16,000,000 fuel per new input with the existing 64 MiB memory cap. On the
64 previously fuel-limited cases, the full set at 16 million
qualified 57. At the same budget the previous 12 rules qualified 36. At
10 million the corresponding counts were 27 and zero. The 64 cases covered
28 IDs with locally authenticated catalog data.
The result supports a provisional budget, with no estimate of discovery rate
or claim of optimality. Pending executables, historical comparison, replay
and offline requalification keep their recorded limits. A new budget changes
the execution identity and cannot inherit an old comparison.

The higher budget moves resource boundaries. The historical A015936 check
still rejects its proposal at input 1226 with 10 million fuel. For the
A361374 program from audit `a2d6beb79`, removing an apparently redundant
initial assignment causes the proposed program alone to exhaust fuel at
1979 under the new limits. The live worker test checks retention of the
original, the failure count, export, replay and restart. See
[the regression](../../tests/test_rewrite_failures.py). Neither case warrants
relaxing coverage.

The earlier HIP medians to first update were 1,874 s cold and 1,738 s warm
using direct activation. Keep direct activation for old saves and for
rechecking invalidated views. The new path verifies a sealed ordered pool
without expanding duplicate audit payloads. A separate compressed parent
encoding retains shared witnesses and integer positions. Both the intact
input and a verified predecessor remain available during publication.

Local CPU observations are directional. They include unrelated machine load
and use no cache eviction.

| Workload | Observation |
| --- | --- |
| 6,144 audits, four distinct winners | Archive activation took 216–247 ms direct and 17–18 ms by snapshot. Both pairs produced identical draws. |
| 1,024 different prompts with fitted offsets, 1,024 winners and parents | Snapshot, direct and exhaustive recovery matched the saved signature. Total restart took 1.73–1.86 s for the snapshot, 1.88 s direct and 1.88 s exhaustive. |
| 10,000 synthetic parent records with many shared witnesses | The test bundle fell from 4,759,547 to 73,659 bytes. Safe loading took 1.08 s before and 0.31 s after packing. Repeated synthetic values compress unusually well. |
| Disposable CPU rehearsal, 2/16/12 workers, 64 proposals, training batch 32 | A ten-second window completed 101 updates and submitted 2,403 proposals with zero worker failures. The saved and restored signatures agreed. A local stand-in exercised the Podman command construction. |
| Failure cases | Corrupt archive rows triggered direct verification. Damaged checkpoints required a verified predecessor. Interrupted sealing left the predecessor available. A bad rehearsal source produced a report and remained unchanged. |

Keep the existing encoder and worker allocation. Collect the compact source
model for local sensitivity work. Keep SQLite, start a separate writable
`tested-v2.sqlite`, and omit the offline journal cache from new history
copies. Leave previously sealed history and rollback databases intact.
This avoids obsolete probes and some future copying. It releases no existing
space automatically. The old standalone writable database can be reconsidered
only after verifying a separate replacement and retiring the prior writer.

**Returned [short rehearsal](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#short-post-g84-rehearsal).**
The G85 copy restored through the verified snapshot with all seven continuation
checks matching. The first optimizer step finished in 9 min 34 s including the
extra parity check. The save took 286 s including 54 s for the first full seal.
The bundle fell from 2.98 to 1.54 GiB. One uncontrolled restart meets the
initial ten-minute milestone. The five-minute target and cold and warm
medians remain open.

The 90-second fixed 2/16/12 training window submitted 75,569 proposals and
completed 804 optimizer steps. Deferred polls used 26.85 s. Two solver calls
hit the 30 s wall limit and one catalog prompt failed. This run gives context
for a future comparison. It used only one worker configuration.

## T205–T207 · Automatic worker counts

The earlier HIP comparison covered 18 fixed streams lasting 1.07–2.98 s.
None filled the original 60 s observation window. The new opt-in controller
acts on actual workers and records [startup separately](quickstart.md#automatic-worker-counts).

On four CPUs, a training pilot kept one checker busy in native code for
56% of the time and assigned for 88%, with 810 ms p95 wait before dispatch.
One and two checkers gave 189 and 239 proposals/s in separate short runs.
This motivated counting sustained assignment with substantial native work
and long waits as a second signal. These exploratory rates include startup.

Two solver stress checks with the initial 2/1/1 split ran alongside the
CPU suite. Repeated fits left
roughly 75 jobs queued with only 8% native occupancy after warmup. The
controller kept one solver and drained 44,891 jobs. Varying the fit inputs
raised occupancy to 88–89%. The second solver started after 15 s, then
headroom fell below one CPU and growth stopped at 35 s. All 13,670 jobs
returned exactly once. These checks exercised the feedback signals under
load and do not contribute to the paired rates.

**First three pairs.** With four available CPUs, rounding down each pool
independently allocated just two of the four variable slots on startup.
Two trials stopped at 2/1/2 and one at 2/1/3. Against fixed 2/2/2, median
paired ratios were 86.2% for proposals, 87.0% for optimizer steps and 80.8%
for drained replay. The solver-heavy replay reached 57.8% of fixed. Median
direct admission p95 rose from 77.9 to 88.9 ms. This failed the criteria
even though all outcomes matched and no workers failed.

Round the combined starting count down once, assigning any odd slot to
the solver pool. This leaves room to grow, reduces exposure to a single
slow fit and preserves the 2/12/12 workstation start. On four CPUs the
revised controller starts at 2/2/1. Keep the same test and thresholds.

**Revised three pairs at `5f18e0a3`.** Each automatic run added one checker
after 15 s, finished its warmup at 20.01–20.03 s and stayed at 2/2/2. Each
arm excluded at least 40 s of training and a drain before timing the next
20 s through its final drain. All six runs started from copies of one
two-sequence fixture. Active training can follow different paths.

| Pair in execution order | Fixed proposals/s | Auto proposals/s | Fixed updates/s | Auto updates/s | Matched replay rate, auto / fixed | Fixed direct p95 | Auto direct p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 fixed first | 115.1 | 91.4 | 5.62 | 4.33 | 99.2% | 75.3 ms | 63.3 ms |
| 2 auto first | 200.0 | 217.1 | 9.49 | 10.65 | 111.0% | 65.8 ms | 58.9 ms |
| 3 fixed first | 190.4 | 181.9 | 9.58 | 8.75 | 93.1% | 60.1 ms | 69.1 ms |

Median paired training rates were **95.6% for proposals and 91.3% for
optimizer steps**. The second measure missed the 95% threshold. Fixed
training alone varied from 5.62 to 9.58 steps/s. Three short pairs cannot
establish a persistent penalty or exclude one.

For each settled split, the separate replay completed 2,880 proposals,
30 optimizer steps and 1,440 timed direct admissions per arm. All six arms
matched on inputs, outcomes and required work with zero pending jobs,
timeouts, losses or handler errors. The median paired replay rate was 99.2%
overall, 101.0% on solver-heavy work, 105.6% on check-heavy work and 99.7%
on mixed work. The number of steps per wave is fixed in this replay.
Median admission p95 fell from 65.8 to 63.3 ms. Median sampled aggregate
RSS was 100.6% of fixed in training and 98.9% in replay.

**Supplementary check.** To reduce the gap between observations, keep two
independent processes warm on copies of the same fixture. Each trained for
40 s and drained before the first measurement. Alternate which goes first
over eight pairs of 12 s plus drain, with only one pool working at a time.
Both settled at 2/2/2. Across the timed blocks the fixed pool completed
16,164 proposals and 778 steps. The automatic pool completed 16,134 and 790.
There were no worker failures, pending jobs or catalog errors.

| Settled training | Fixed | Auto | Aggregate auto / fixed | Median paired ratio |
| --- | ---: | ---: | ---: | ---: |
| Proposals/s | 160.97 | 159.00 | 98.8% | 104.3% |
| Optimizer steps/s | 7.75 | 7.79 | 100.5% | 104.2% |

Automatic sizing ran faster in the first four pairs and slower in the last
four. The paired optimizer ratios ranged from 60% to 124%. This check
supports similar aggregate rates when both paths reach the same split.
It leaves the primary optimizer threshold open.

Keep automatic sizing opt-in. Include it in the next combined HIP validation
against 2/16/12 on the same saved state. Record time to settle separately,
then measure equal steady windows including drains, with identical replay
work and the existing latency, capacity and failure checks. Retain per-window
rates so changes in load are visible. No separate HIP command is needed now.

## Local follow-up after G84

See [recovery and encoder experiments](local-research.md) for the CPU
prototypes, full-term comparisons, limitations and recommended next steps.

## T208–T214 · Final local checks and workstation handoff

**Recovery.** On the [same disposable checkpoint](local-research.md#what-could-shorten-recovery)
with 4,096 parents and 1,024 loop winners, four integrated runs matched the
earlier signature. Median opening time fell from 6.396 to 2.452 s and loop
capture from 2.676 to 0.975 s across separate CPU runs. The checkpoint format
and commitments are unchanged. The worker reads up to 64 prompts in order.
Each capture or restore caches up to 16 index lists and reuses a check only
for an exactly equal list. The cached and uncached checks agreed on all
1,200 variations, including malformed integers. Eligibility, prompt, digest
and winner checks still run on each record. Template verification copies
the SHA-256 state for the common JSON prefix only for canonical keys.

**Historical regression.** The external G52 tests exposed two assumptions
in the assessment code. All 1,266 pairs used 10 million fuel per input.
The helper had compared them against the current 16 million default.
It now rebuilds both sides and probes with the historical limit, checks the
full executable and rejects mixed limits. All 574 rejections and 256
inconclusive cases reproduced. New programs still use 16 million.

The 12-rule baseline retains its exact selection checks. With 27 rules the
two A000004 examples eliminate a dead loop, agree over all 1,001 positions
each and qualify on the authenticated files. Both rule sets recovered
42 values for A321421, 993 for A028310 and 1,317 for A040002, with all
published pairs checked through the 10,001-term cap. The historical
commutation proposals for A000004 remain rejected. These checks distinguish
the recorded proposal from the one produced by today's rules.

**Worker comparisons.** A CPU exercise of the workstation replay sizes used
2/16/12, 2/12/16 and 2/12/12. Each configuration completed 1,440 measured
proposals, 15 optimizer steps and 720 direct admission samples. The ordered
outcome digests matched. Process counts exceeded the local CPU quota in
this explicit sizing check, so it supplies no throughput comparison.

The first installed CPU rehearsal ran alongside other tests on the larger
disposable checkpoint. Automatic sizing settled at 2/2/1. Compared with
2/2/2, the paired medians for proposal and optimizer rates reached 54.3%
and 69.4% and the ratio of direct latency p95 medians was 131.9%.
The controlled outcomes matched. These two-second windows exercised the
report's failure criteria. Large drain times and competing CPU work limit
interpretation. After this test the launcher began reporting the initial
backlog separately and skipping warmup when the split stays unchanged.

**CPU validation.** All 80 Rust tests and all 854 Python CPU cases passed
across the integrated and focused runs. Two HIP tests were deselected.
The main Python run excluded the rehearsal and passed 838 cases. The seven
G52 cases skipped without external inputs passed on the authenticated
archives and historical guest after T214. That run also covered the five
additional current-rule cases and the fuel regression. The three rehearsal
cases covered the standalone path, combined path and failure packaging.
Focused reruns overlapped the main suite and count only once.

The CLI and installed wheel checks passed outside the checkout. They covered
the native build revision, licenses, guest execution, training restart and
clean-state verification. Warnings concerned the optional NumPy dependency
and unused Rust catalog members. The [workstation command](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#short-post-g84-rehearsal)
pins both script and image build to `de88eabf0cd0fffce648b710f32a33f298da2a69`.

The final launch check used the archived shell script and installed wheel
on the larger CPU fixture. A local stand-in checked the Podman arguments
and read-only mounts. It substituted CPU and two-second windows. No HIP
image build or device test ran here. All seven continuation fields matched
and the 1,053,158-byte ZIP passed its integrity check. The script finished
122 restored jobs in 8.4 s before measuring throughput.

Both arms used 2/2/2 and needed only one warmup between them. Outcomes
matched across all six controlled replays, with zero failures or pending jobs.
One ordinary fixed-window fit for A086944 reached the 30 s solver limit.
The ZIP recorded the cause, subset, entry, cursor and elapsed time. That
window's 28.8 s drain pushed its paired proposal ratio to 7.90. The much
shorter CPU controls also missed the replay rate and direct p95 thresholds.
This illustrates why the report separates completion from passing the
[measurement criteria](contracts/measurements.md#studies-58--recovery-storage-and-workers).
It cannot establish an advantage for either launch mode.

## T213 · Combined HIP return

The 1,116,295-byte return (SHA-256
`a4467c9f0543970aed5e972e29a537cc982c75bcf77d004dd472cf3f10f177fc`)
passed ZIP integrity. HIP `de88eabf0cd0` used the same G84 checkpoint
`7aef7b0f258f` as the earlier private rehearsal. The compact model loaded on
CPU and matched its publication and weights digest. Total reported time was
47 min 38 s. The launch stayed unchanged.

**Continuation and simplification.** After 588 updates, all seven G85 fields
matched on reopen including the next draws, pending work, search and 899,064
verified structures. All 2,691 audits used 27 rules and full checking.
Ten queued programs retained 10M fuel. The remaining 2,681 used 16M. Of 2,291
comparisons (23 reused), 2,287 agreed, four improved and none were rejected,
inconclusive or unchecked. Another 400 were identical. This supports proceeding
with full comparison during the rebuild.

**Recovery.** Direct G84 initialization took 1,753.5 s. Saving took 152.6 s
(previously 286.2), including 65.0 s loop capture, 36.8 s parent packing and
38.6 s sealing. The first update after snapshot restart took 415.0 s
(previously 574.2), or 411.1 s excluding the parity probe. Selection took
134.6 s, archive activation 115.3 s and search restore 158.4 s. Keep the
snapshot. The 300 s target remains unmet. This single cache state cannot
establish medians.

**Workers.** Startup added four check workers over 65.3 s, settling at
2/12/16 against fixed 2/16/12. Ratios recomputed from the paired rows include
drain. Each matched replay used a fresh workload at the measured split.

| Pair | Proposals ratio | Update ratio | Fixed / auto drain (s) | Replay rate ratio |
| --- | ---: | ---: | ---: | ---: |
| 1 | 11.025 | 11.333 | 0.86 / 21.48 | 1.073 |
| 2 | 0.724 | 0.706 | 4.86 / 18.29 | 0.867 |
| 3 | 0.842 | 0.837 | 5.30 / 16.78 | 1.041 |

Matched outcomes agreed. Replay direct p95 was 14.15 vs 14.39 ms and
peak RSS ratios were 0.958 in replay and 0.987 during training. Ordinary
training missed both 0.95 medians and the failure check. Each auto window
had one 30 s solver fit timeout (A129702, A133383, A147529). The first
fixed window completed just eight updates. The 113 restored jobs drained in
29.3 s including a timeout on A118451. Startup had two more fit timeouts
(A108389, A109550). A122036 and A144134 had insufficient terms. No paired
window left outstanding jobs. Different entries and long drains dominate
these short samples. The operator subsequently selected automatic startup
as the default for convenience with an explicit fixed override.
Neither a causal slowdown nor production parity is established.
No further HIP trial is needed for the stopped conversion.

## T215–T216 · Maintenance inputs

At `5d0be651` the four baseline modules passed all 72 CPU tests. The installed
native build `0a91af56` has unchanged crate sources, 27 rules and a 16M default.
G52 selected program rows and catalog projections support local controls. The
G84 return supplies publication identities, timing and compact weights. It omits
the active database and the historical model inventory. Preserve the existing
launch selection, image, archive, catalog, earlier and writable history and all
rehearsal results through verification. A two-save synthetic fixture independently
checks three current templates, a superseded binding, a fallback and an ineligible
audit. Two winners should remain after the merge.

## T217–T219 · Does redraw pay for itself?

**Keep ordinary independent draws and edits.** The [pilot](research.md#does-simplification-erase-random-work)
repeated at seeds 215–217 (4,856, 4,865 and 4,770 newly simple returns per
10,000). Most identical shapes still require a test against a particular
prompt. Counts below use `assessment/proposal_loss.py`.

| Source | Valid changes | Parent shape recovered | Range across seeds |
| --- | ---: | ---: | ---: |
| G52 winner, ordinary expression | 14,245 | 346 (2.43%) | 2.18–2.67% |
| G52 winner, stateful | 15,021 | 0 | 0% |
| Rotated winner as donor | 14,284 | 336 (2.35%) | 2.27–2.49% |
| Generated visible near miss, ordinary | 1,408 | 165 (11.72%) | 10.74–12.63% |
| Generated near miss, stateful | 1,448 | 0 | 0% |
| Rotated near miss as donor | 1,395 | 191 (13.69%) | 11.37–14.93% |

Of 15,258 ordinary winner attempts 1,013 were already identical. Among the
346 structural reversions, 39 changed slot maps and 152 were parameter-free
with all fitting positions. In 8,772 deliberate refits the template stayed
fixed and 8,333 changed the fitting subset. None count as edits erased by a
rewrite. For each seed the near-miss control used the first 500 changed
native mutations of the sorted G52 panel with a successful fast fit and some
but fewer than all visible matches, then a second mutation at seed + 1,000.
Rotating the panel by one simulates a donor. These selected parents do not
estimate live frequencies. Seed ranges describe variation on these panels.

**Paired CPU check.** Use 128 proposals per prompt, the three seeds above,
the first 40 supplied terms of A000004, A000012, A001477 and 45 G52 winners
ordered by SHA-256 of ID with at least 40 terms. Fit on the first 20 only.
Generate one alternative for a normalized repeat within the same prompt and
budget, keeping the original if the alternative also repeats. Alternate arm
order. Include generation, observation, fast fitting, visible scoring and
independent qualification of visible exact fits against the local 40-term
fixtures. These are finite controls. They confer no catalog credit.

| Totals across three paired runs | Ordinary | Redraw |
| --- | ---: | ---: |
| Fit opportunities | 18,432 | 18,432 |
| Generated / replaced | 18,432 / 0 | 24,149 / 2,063 |
| Fitted / needing solver | 10,474 / 5,966 | 10,288 / 6,082 |
| Distinct grounded fits summed per trial | 8,609 | 8,499 |
| Visible exact | 291 | 293 |
| Distinct verified programs by trial | 8, 10, 9 | 9, 10, 10 |
| Entries passing per trial | 3, 3, 3 | 3, 3, 3 |
| Elapsed s | 9.61, 9.74, 10.95 | 9.48, 10.23, 9.99 |

Redraw generated 31% more candidates and produced fewer distinct ground
fits in all three trials. The same three simple controls passed. Rates
overlap and each arm omits nonlinear solver execution. Different bindings
and execution limits could change the usefulness of any individual repeat.
Do not infer a speed gain or spend a HIP run on filtering.

## T220–T222 · Model retention and inventory

On a disposable state the recovery path rebuilt a missing scoring file and
a corrupt one from checked generation bundles. The rotation check kept the
older full save. All three model exports loaded and scored after hiding the
old state. Two independent runs with the same generation numbers retained
separate receipts. Corrupt retained weights failed verification. A missing
export without a bundle blocks releasing the affected original.

The inventory protected dependencies, changed identities, busy writers,
potential evidence, hard links and symlinks. The fixture removed one reviewed
disposable test directory, then measured zero on a repeat. The workstation
invocation only inventories assets for retirement. See the [host inventory
and model gaps](workstation-results.md#inventory-and-retention).

## T223–T227 · Stopped conversion on CPU

The converter reads the winning audit in the verified training order. It
checks the entry, binding rank, source, guest, old history and target. It
lowers the entire batch at the new limits, groups catalog reads by entry,
shares indexed WASM work within a batch and writes stable results through a
single coordinator. At most two batches per evaluator can be outstanding.
After a simulated full disk, the last input alone ran on resume. Serial and
parallel verdicts agreed, including the 10M to 16M transition, the replacement
of a binding and the merge. A changed head, missing history or damaged
committed origin blocked publication.

The first grid used the recovery fixture (1,024 loop winners, 3,098,624
terms, 4,096 visible parents, 100,000 novelty records) on a four-CPU quota.
One pass per cell included source verification, evaluation, publication and
cleanup of worker processes. All six ordered result digests began `692ec3064328`.

| Workers | Batch | Wall s | Inputs/s | Qualification worker s | Sampled WAL peak MB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 16 | 55.07 | 18.6 | 38.8 | 11.8 |
| 1 | 64 | 28.46 | 36.0 | 15.6 | 13.6 |
| 2 | 16 | 30.67 | 33.4 | 44.3 | 11.8 |
| 2 | 64 | 17.74 | 57.7 | 15.5 | 13.6 |
| 4 | 16 | 27.82 | 36.8 | 76.8 | 11.8 |
| 4 | 64 | 14.66 | 69.8 | 17.8 | 13.6 |

Peak sampled output was 53.6 MB. Coordinator and largest child high-water
RSS across runs reached 435 and 385 MiB respectively. Batch 64 helped more
than increasing the pool at 16. Prefer 64 and leave cores free for the writer
and storage. This fixture repeats one executable and had no changed pairs.
The first grid preceded the extra input history and loop-witness checks.
At 899,064 winners, 10.41 inputs/s would consume a whole day even before
packing, training and verification. The 4 × 64 fixture rate would imply
3.6 hours solely for a similar evaluation mix. The reported G84 population
is heterogeneous. Use measured live rates and allocation growth to revise
the estimate.

## T228–T229 · Independent replay and retraining

With the original state and history renamed out of reach, the new CPU fixture
listed its programs, replayed the selected entries and rebuilt after withdrawing
`add-zero`. The historical reader also replayed from the offline archive and
lineage chunks alone. A damaged chunk was rejected. Recomputable test caches
are excluded. Keep the originals until the host's dependencies and model gaps
have been reviewed.

A forced stop after a durable optimizer step and a subsequent restart produced
the same weights, optimizer, RNG state, pending search, coverage and next normal
learner step as uninterrupted CPU training. This checks the checkpoint boundary
on a fixture. The HIP panel measures teacher-forced token loss on a fixed sample
of training targets and cannot measure generalization.

## T230 · Stopped operator rehearsal

The [pinned command](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#stopped-maintenance) uses
`54dec8c45bf0350016fcb4d5e312f7e0b311fb80`. The shell ran from a Git archive
using the installed CPU wheel outside the checkout. A Podman stand-in
checked the revision, devices, network and mount lists and launched each
Python stage on CPU. The second invocation had no old input mounts. A second
name for the same history is resolved once. The workstation must still test
the real image, read-only bind mounts, actual programs, GPU and free space.

The loop fixture used four processes and batches of 64. It verified 3,098,624
indices for 1,024 winners. The 36.8 s inside the two Python stages included
9.0 s converting, 0.8 s checking history, 3.3 s sealing, 5.2 s restoring the
new pool, 2.1 s learning and 3.5 s reopening the disposable update. This
excludes image construction and process startup. Peak sampled allocation
was 110.6 MB extra and 150.1 MB including retained state and histories.
The early estimate was 82.7 MB extra. Temporary and post-training costs
can exceed that estimate. Keep the reserve and check actual space throughout.

In 32 steps, 1,024 draws reached 664 different targets. The same 448 panel
tokens scored 3.7381 then 1.3092 mean loss. A separate copy replayed an audit,
released four discovery pages and published and reopened G3. The trained
candidate stayed at G2. The 5,201-byte ZIP passed CRC checks. Repeating the
earlier wrapper at `3b8208d4` retained the exact trained digest and all 32
steps. The installed-package test also exercised the embedded guest, native
revision, licenses and clean-state path with no loader override.

Across the local runs all 80 Rust tests and 871 non-HIP Python tests passed.
The latter includes 845 ordinary tests, the skipped G52 regression replay
rerun with evidence, 11 G52 qualification cases and 14 maintenance and
retention cases. Focused reruns exercised the format check and both worker
launch modes. Two HIP-only tests require a workstation. No live selection
or retirement was performed.

## T231–T232 · Stopped HIP build and review

The [workstation report](workstation-results.md#stopped-maintenance-review)
reconciles the input, qualification, grouping, optimizer and model totals.
SC-015 and SC-016 meet their full-run checks. The 21 local assessment,
maintenance and retirement checks passed after adding the legacy model diagnostic.

## T233 · Stopped switch and first live save

The [HIP switch](workstation-results.md#t233--approved-selection) passed in
22 min 44 s. The operator verified rollback to G84 before starting G2 and
recovered the new G3 with a passing replay. Both older roots moved under
`~/oeis-state/rollback/`. Their [model inventory](workstation-results.md#older-models)
confirms 25 available original generations already preserved and 80 absent
from both roots. T233 retired no data.

## T234 · Independent verification and cleanup inventory

The [HIP return](workstation-results.md#hip-return) passed in 22 min 1 s.
All 110 preserved model receipts and scores matched. The disposable G4
reopened and replayed successfully, leaving G3 unchanged. The operator
accepted the original G1–G80 gap and approved the [complete cleanup list](workstation-results.md#proposed-cleanup-list).
The [HIP cleanup](workstation-results.md#hip-cleanup-return) passed in
26 min 55 s. All eleven directories, both obsolete aliases and the approved
test image were removed with zero exceptions. The host kept 84 evidence
files. Free space increased by 590.99 GiB before image removal and by
616.17 GiB overall. G3 recovery, scoring and replay matched T233 exactly.
This covers the workstation portion of SC-018. The final installed checks
below cover unsupported-format rejection and the retained operations.

## T235 · Public consumers before retirement

| Consumer | Required after migration | Compatible reference for earlier work |
| --- | --- | --- |
| [README](../../README.md) and [HIP launch](../../scripts/run-hip.sh) | Catalog build, normal training and restart, monitoring, status, listing, archived replay and simplifier failure export and reproduction | `22e7be5e` for pre-cutover readers, `requalify`, `clean-state`, the older locked selection and rollback |
| [Image](../../Dockerfile) and [distribution](../../pyproject.toml) | One `oeis-learn` entry point, versioned extension, embedded guest, Z3 runtime, Torch, provenance, notices and licenses | `22e7be5e` includes the temporary conversion implementation. Assessment code and operator scripts are separate read-only mounts. |
| [CPU CI](../../.github/workflows/cpu.yml) | Rust and Python regression suites, installed wheel/guest test outside the checkout | `22e7be5e` retains the original historical fixtures and maintenance tests. |
| [HIP CI](../../.github/workflows/workstation.yml) | Revision-labelled image, smoke, trace and worker replacement | Keep `tests/workstation_smoke.py`, `tests/worker_interrupt.py` and `scripts/profile-hip.py` while referenced. |
| Completed studies in Git | Reproduce from their recorded inputs when needed | Initial validation `7d121e229c7c`, all-rules launcher `e71aa051` with engine `3382cf1a1c0f` and worker benchmark `51a22885dd26`, combined rehearsal `de88eabf0cd0`. |

A stopped, unsupported version fails before creating a lock, journal or shared
memory file. The diagnostic directs the operator to the writing Git revision.
Transactions with live sidecars retain normal SQLite handling. The last
compatible parents are recorded at each removal below.

## T236 · One active archive

The final tree containing the pre-cutover readers, rewrite withdrawal, staged
conversion, switch, review and cleanup tools is `535462c4`. Use a separate
checkout of that revision for historical work. The current writer and readers
require archive format 6 with indexed qualification v2. A snapshot is an
authenticated acceleration of the same training view. Missing or unsound
snapshots fall back to verified reconstruction. Replay checks the executable
and its own archived evidence independently of the training view.

CPU checks covered unchanged unsupported archives, corrupt evidence, pending
loop checks, failure export, source attribution, sealed comparisons and model
receipts. A disposable format-6 installation created with the cutover engine
reopened G3, replayed A361374, scored its model and the retained models, restored
the sealed evidence into a separate directory, trained, saved and reopened G4.
This test used a small fixture. The workstation installation was untouched.

## T237 · Retained tools and diagnostics

Use `535462c4` for the complete research and conversion tree. The last parent
containing the remaining assessment harnesses and profiler suite is `db793aff`.
The simplified scanner and solver use one path. The comparison test now clears
the real execution cache between isolated jobs, then measures reuse across jobs.
The worker deadline test blocks the native library in a test process, including
during model extraction. Production no longer serializes SMT queries or records
study panels.

| Retained tool | Current use |
| --- | --- |
| Installed `oeis-learn` | Prepare the catalog, run and recover, inspect saved publications, list, replay, score and restore cold evidence |
| Failure export and CPU reproduction | Preserve individual occurrences, executable pairs, actual limits and the guest for checking a first difference |
| `benchmark` and the progress monitor | Use the same interval calculation for active-time throughput and first qualifications. Surface queues, worker occupancy, scaling, failures and waits |
| `run-hip.sh` | Launch or monitor the same learner in the workstation image. Honor the managed catalog, revision and immutable image |
| Phase timing, worker handoffs and [`profile-hip.py`](profiling.md) | Measure ordinary capacity, isolate Python stacks and ROCm activity, compare lifecycle costs, inspect stalls and calibrate observed model shapes |
| CPU and workstation tests | Check the wheel, native guest, cold start, restart, installed profiler, marker boundaries and replacement of a killed worker |

Automated checks use the same installed program on CPU and in the ROCm image.
The recorded study tables, upstream notices, minimized failure witnesses and
policy tests remain in the repository. The one-time host collectors, control
implementations, conversion commands and study-only fixtures are in Git.

## T238 · Final checks

### Maintenance requirements

The [maintenance requirements](spec.md#maintenance-after-the-rehearsal)
cover the completed operation and the tools needed afterwards. The earlier
measurements used the revisions in the [operation log](quickstart.md#historical-revisions).

| Requirement | Evidence and outcome |
| --- | --- |
| FR-031 · Stopped input | The [CPU checks](#t223t227--stopped-conversion-on-cpu) rejected a changed source. The [separate build](workstation-results.md#stopped-maintenance-review) reconciled all 898,986 current G84 winners. The two measured stages took 9 h 48 min 49 s and peaked at 87.86 GiB extra, 605.25 GiB including source and mounted history. The [approved switch](workstation-results.md#live-save-and-recovery) verified the pin and reversed the exchange before selection. |
| FR-032 · Full comparison | [All 27 rules](workstation-results.md#winner-reconciliation) ran with one guest, 16M fuel and 64 MiB per side. There were 209,187 unchanged executables and 689,799 agreements over 3,086,987,535 comparison positions. Independent qualification checked 4,123,604,281 positions. All 5,851 entries survived with 466,456 representatives and 432,530 merges. No input was skipped, unresolved or ineligible. |
| FR-033 · Retraining | The [CPU interruption check](#t228t229--independent-replay-and-retraining) matched uninterrupted weights, optimizer, pending search and next step. [HIP retraining](workstation-results.md#training-and-continuation) continued the existing optimizer for 14,577 updates of 32 draws without discovery credit. Loss on the fixed training panel fell from 0.72483 to 0.27930. Only ordinary continuation advanced the learner from 12,854,874 to 12,854,875. Generalization is unmeasured. |
| FR-034 · Variation | [Three CPU trials](#t217t219--does-redraw-pay-for-itself) found 4,770–4,865 newly trivial returns per 10,000 independent draws. Only 346 of 14,245 changed ordinary winner edits recovered the parent shape. Redraw generated 31% more candidates for 8,499 distinct ground fits against 8,609 with ordinary draws. Keep ordinary draws and edits. |
| FR-035 · Retention | [Independent verification](workstation-results.md#hip-return) matched 110 retained scores covering 105 distinct weight sets, scored all three active models, checked 898,986 lineage references and 17,177 history blocks, and reproduced the A361374 rejection at index 1,547. The operator accepted the [original G1–G80 gap](workstation-results.md#older-models). [Approved cleanup](workstation-results.md#hip-cleanup-return) freed 616.17 GiB net. G3 and its G2 predecessor remain recoverable. Full pre-switch training rollback ended with cleanup. |
| FR-036 · Single workflow | The [retained tools](#t237--retained-tools-and-diagnostics) operate on format 6. The [installed checks](#installed-workflow) exercised CPU operation, independent replay and scoring, and rejection of other formats before writing. Use `535462c4` for the last complete historical tree. |

### Installed workflow

The release checks used the application at `573e0e19`. Changes through
`0491245c` affected tests only. The cross-target check now verifies both
bindings in either completion order. The interruption fixture stops at the
requested Z3 call without loading a second copy of the solver.

* All 80 Rust tests passed with `cargo test --locked --workspace`. The Rust
  test build omits Python bindings and flags three groups of catalog members
  as unused. The extension build with `cargo check --locked -p oeis-core
  --features pyo3 --release` used those members and emitted no warnings.
* All 455 CPU tests passed locally against the installed wheel with Python
  3.12 and PyTorch 2.16 CPU. The [hosted CPU job](https://github.com/grugnog/oeis-learn/actions/runs/50342318004)
  passed Rust, launcher, Python and isolated wheel checks. The standalone
  test ran outside the checkout without a library path override. It verified
  the embedded guest, native revision, notices, training, save, reload,
  listing, replay and scoring.
* [Retirement checks](../../tests/test_retirement.py) opened stopped
  databases marked 1–5 and 999 for inspection and training. Both attempts
  refused each database and named `535462c4`. Directory file names and bytes
  stayed identical, including the absence of a new writer lock.
* An isolated copy of a small G3 fixture from the cutover engine restored
  the sealed evidence, verified its retained scores, replayed A361374 and
  preserved the G3 score across a G4 restart. A separate installed CLI run
  on a fresh copy saved G4 and G5, rendered both monitor streams, listed
  programs and reproduced its one exported failure. The G4–G5 benchmark
  counted 450 proposals, 1,704 decoded tokens, 159 updates and zero worker
  failures. A deliberate worker kill in the interruption test also passed.
  These counts check reporting on a fixture. They do not estimate HIP speed.
* The [workstation job](https://github.com/grugnog/oeis-learn/actions/runs/50342318072)
  built the revision-labelled ROCm image and ran the installed learner on
  CPU. The profiled stop published a valid save. Unprivileged trace capture
  verified the marker boundaries. Worker replacement and restart passed.

These checks complete SC-018 alongside the [T234 host results](#t234--independent-verification-and-cleanup-inventory).
T238 required no additional workstation command or upload. The selected HIP
installation still uses its verified image from `54dec8c4`. These checks
did not deploy a new image or measure GPU performance.

## G4–G7 fuel and worker review

The two parts of `oeis-G4-KrqDaj.zip` joined to 35,188,568 bytes, SHA-256
`d323cbb80198ff2b7f4e545985c061d6f71349476d2e0f9c4e120eccda520f75`.
All ZIP members passed CRC checks. The export covers G4 through G7 of
`07e09abfbd8a4aa0ad6df4ef88d59a11` at `ee495738`. CPU replay used the
archived guest `dde6818c7583bf75e0508c6c43327c37e98da1b1f8d1acf80db34d9ede6cadc6`,
16 million fuel per input and 64 MiB. The [replay command](../../README.md#track-and-replay-simplifier-failures)
reproduced all 780 distinct cases across 895 occurrences with zero mismatches.

| Save | Comparisons | Improvements | Value → fuel limit | Fuel limit → invalid | Both hit limit |
| --- | ---: | ---: | ---: | ---: | ---: |
| G4 | 120,331 | 361 | 4 | 1 | 222 |
| G5 | 139,691 | 410 | 6 | 0 | 255 |
| G6 | 141,760 | 435 | 5 | 1 | 217 |
| G7 | 114,571 | 360 | 2 | 1 | 181 |
| Total | 516,353 | 1,566 | 17 | 3 | 875 |

The denominator includes 383,331 fresh comparisons and 133,022 reused
decisions. There were 513,892 agreements and no numeric disagreement alerts.
An improvement recovered a value and passed the comparison. The guard kept the
original for independent qualification on all 20 rejections (0.0039%) and
875 inconclusive comparisons (0.169%). None of these 895 occurrences was
marked as a representative. Improvement counts do not measure discoveries.

### Why removing a store cost more fuel

The G4 report at model 12,858,037 had 11,647 comparisons. Its one rejection
was A376663, audit `bf82dd39f737`, at index 4,040 after 4,039 equal values.
The only rewrite was `dead-store`. Both programs iterate `b0 = 3 + 3*b0`
and return 1. The original also assigns `2*(1+b0)` to an unread local
after the loop. The original needed 15,769,512 fuel, the simplified program
16,000,382. The guard correctly rejected a loss of coverage by 382 fuel at
the configured limit. The original subsequently failed qualification on a
term mismatch. Its value of 1 describes program behavior only.

[Lowering](../../crates/oeis-core/src/lowering.rs) emits a literal entry for
each occurrence. The [runtime](../../crates/oeis-core/src/runtime.rs) loads
them into the [bigint arena](../../crates/oeis-bigint-guest/src/lib.rs)
before the loop. Removing the store reduced four literals to three. In a
diagnostic copy, appending one unused literal `1` with the simplified Wasm
unchanged reduced the threshold to 15,763,265. Substituting a store of
literal `1` cost 15,763,311 and a store of the existing `b0` cost 16,000,384.
This isolates sensitivity to the literal table. It does not establish the
exact allocator mechanism or justify padding production programs.

### Testing higher budgets locally

For each distinct pair, vary only fuel in the frozen rules. Double the
upper bound as needed, binary search each side at the recorded first
difference and check the boundary and one less. With sufficient fuel,
775 pairs produced equal values and five produced the same invalid operation.
The export supports replay of those inputs. It cannot establish equivalence
over the entire catalog or estimate a new discovery rate.

* The 16 distinct value losses needed 16,000,076–16,011,511 fuel on the
  proposed side. Median cost increased 1.56%, maximum 4.53%. The other two
  distinct rejections, A024215 at 6,682 and A168547 at 8,735, reached the
  same invalid operation once the original had enough fuel.
* All 11 dual exhaustions in the initial report eventually returned equal
  values and each proposal was cheaper. Across all 762 distinct dual
  exhaustions, 737 proposals were cheaper, two tied and 23 cost more.
  Median cost fell 1.19%. At 17 million on those same inputs, 445 pairs
  agreed, 312 proposals alone returned values and five pairs still exhausted.
* In a separate synthetic sweep from each of the 16 recorded indices through
  the next 1,000 integers, 17 million moved the rejection later in 14 cases.
  The other two stopped at dual exhaustion. For A376663 the first rejection
  moved to 4,042 at 16,012,000, 4,161 at 17 million and 4,311 at 18 million.
  These extra integers were not checked against published terms.

**Recommendation.** Retain all rules, full comparison and the current
16 million limit. A later budget study should compare the same broad sample
of programs, including successful ones, on qualification coverage and
execution cost. Tuning to first failures alone would miss shifted boundaries.

### Worker evidence

The 2,607 progress reports span 13,744 seconds including 435 seconds of save
stalls. The first report already carried 5,513 solver deadlines, 44 handler
errors and five worker losses. At model 12,858,037 only the solver count
had changed, up nine. Two of those timeouts occurred in the displayed
55.28 seconds with 26,700 proposal waits. At the end the solver count was
6,123. The other counts never rose.
All 610 new events had distinct solver timeout receipts, about 160 per hour
or 74 per million solver starts (8,245,142 starts in this interval). Their
elapsed times summed to 18,386 worker-seconds, about 11.1% of nominal
12-slot wall time. This includes time waiting to run and gives no direct
measure of CPU cost or the benefit of shortening the 30-second limit.

Automatic sizing settled at 2/12/14 after 50.2 seconds. Of 2,595 settled
live reports, 1,629 showed waiting fast jobs and no assigned fast worker.
The fast queue had median 89 and peak 115. The coordinator drains replies
just before reporting. Those snapshots cannot establish idle time. Proposal
deferrals occupied 3,362 seconds (24.5% of elapsed time).

The [monitor](../../scripts/monitor-progress.py) and [system profile](profiling.md)
now use assignment and service time divided by available slot time. A
disposable CPU run of a small fixture verified the distinction. In a separate
15.39-second traced window, the ordinary counters agreed with detailed
handoff measurements within 0.08 percentage points for assignment and
0.001 percentage points for service across all three pools. These checks
validate the counters locally. The original HIP log lacks service timestamps,
so actual occupancy on that host remains unknown.
