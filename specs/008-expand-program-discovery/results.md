# Local implementation evidence

For the selected implementation and current checks see
[selection and trade-offs](#selection-and-trade-offs) and the
[cutover inventory](retirement.md). Earlier commands, cost comparisons
and candidate descriptions refer to their recorded source revisions.
The [quickstart](quickstart.md) covers the retained system.

## Baseline and inputs

The reference is f722d1cf. Its src, crates and tests are identical to the
locked d3454acb build used for the six [baseline groups](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/quickstart.md#setup-and-baseline).
85 passed in 57.06 s. Python 3.12.14, CPU Torch 2.15.0, Z3 5.4.1.0,
Rust 1.100.1 with wasm32-unknown-unknown. Four-CPU quota, one thread per
numerical library, default fixture workers 1/2/2 unless overridden by a test.
Source trees 00cb2a8ecfc0ea2ae7c8dd71dabb0be64dfb2444 (src) and
9567530dc448976f86af401975f486989502ab05 (crates). Guest SHA-256
df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2.
Cargo.lock SHA-256 3383240f4289b8752824210e890008dfb112b63083d1ec0e851c54efbafaa7bf.

Run from this directory with the reference learner on the import path.

```bash
python study/inputs.py "$EXPORT" "$RECEIPT" --earlier "$EARLIER"
python study/panels.py "$EXPORT" "$PRIVATE/panels.json"
PYTHONPATH="../../tests:$PYTHONPATH" python study/stopped.py "$PRIVATE/frozen" > "$PRIVATE/manifest.json"
cp -a "$PRIVATE/frozen" "$PRIVATE/replay"
PYTHONPATH="../../tests:$PYTHONPATH" python study/stopped.py --restore "$PRIVATE/replay"
```

Export, catalog and compact models passed the receipt checks. The additional
model versions are 12,840,297 and 13,370,914. Weight digests agree with the
saved summaries. Only generation 29 has a separate checkpoint digest in the
manifest. Full optimizer snapshots are unavailable for this historical run.
The 451 unavailable prompt rows are accounted for by the exporter's failed
projection recovery. Their IDs were omitted. Never infer an empty result for
those IDs. The settled interval reproduced 45,446,913 submissions and 333
first entries. No per-binding arrival trace was exported.

The read-only stopped copy has manifest digest
8aa49ee633155ba48e9249733805d3b89e8f9516ec9d168d174b8cca684843e0.
A fresh process restored generation 2, writer version 2, optimizer, outstanding
work and the pending training draw. Regeneration reproduces the cases, not
timestamps, random run identifiers or physical SQLite bytes.

Panel SHA-256 9f2da370543f5dad58e44f170592169b3c08b9dd592253b8bb19ce3f5be01250.
Connected by entry, named family and original/selected/proposed structure,
17,324 rows are exploratory and 9,609 uniform development controls. Exclude
5,661 mixed holdouts. The independent reserve has 410 rows on 363 entries,
none with complete raw files in the first export. Do not inspect outcomes
until the rewrite candidates are frozen. Family IDs group dependencies,
without claiming mathematical kinship. For chronological retrieval hide
all solutions, clones and later records after generations 1 and 18. Exclude
inspected families, leaving 788 and 335 queries respectively before further
exposure checks. The two cuts overlap. Use clean synthetic families as a
separate control. Neither archive scores nor these splits certify unseen families.

## Comparison protocol before implementation

Use the controls, independent oracles and interventions in the
[validation contract](contracts/validation.md). Fix prompt split, executable,
verifier policy and budgets within each pair. Use cold empty state and warm
repeated keys separately. Pair on identical inputs and seeds 8, 19, 31, 53.
Start with both orders and repeat both when noisy. End after the declared panel,
or retain completed pairs on an operator stop. Never stop for a slow estimate
or zero gains. Run timed units exclusively, outside builds, tests and other
comparisons. Record CPU and elapsed time, cgroup competition, throttling,
cache conditions, input and source receipts, missing signals and limitations.
Report deterministic counts separately. Re-run contaminated units before selection.

| Decision | Pair and fixed baseline | Primary evidence and risk |
| --- | --- | --- |
| Index, probing and arithmetic | Same synthetic and archived binding, exhaustive oracle and direct calls | Exact IDs and residuals, CPU per resolved program, calls saved versus witness and build costs |
| Joint work and storage | Same arrivals and full coverage, independent ordered checks | Recovered ends, first failures, age, drain, spill, bandwidth, saves and fairness |
| Migration and review | Same stopped copy and edits, independent rebuild | Reconciled support, stale work, unchanged input, rollback and cold restore cost |
| Rewrites | Same bound originals, existing rules and equal limits | All outcomes, bits, saved work and deliberate fallback |
| Retrieval and fitting | Same eligible family, current donor and fast plus Z3 | Verified rediscoveries at matched fit and time, different valid answers and refresh cost |
| Allocation, balancing and system changes | Fixed controls in contract, identical opportunities, optimizer work and seeds | Distinct gains per active hour and per 1,000 fits, diversity, exposure and combined cost |

The initial budget was zero device minutes. The [workstation decision](#workstation-decision)
records the remaining overlap question after CPU validation. No live policy
change or migration has been activated.

### Supplemental data for the sealed reserve

The standard-library collector `python3 study/sources.py` uses the exact
generation 29 ZIPs and an unchanged read-only pinned catalog. If they moved,
supply `--export DIR --catalog DIR`. It selects 811 distinct IDs before consulting
source availability, including the 363 held-back IDs, the 335 later queries
and a seeded sample of 128 uniform development IDs, with overlaps removed.
Keep all numbered parts private. ZIP size controls segmentation only. It
reports main-only, unavailable and conflicting sources independently. Test
coverage includes reconstructed multi-part data and refusal to replace an
existing output. Collection is for verification only.

## Foundations

- The public serial oracle reopens the original, authenticates the entire
  stream, and executes the supplied frozen WASM independently per recipient.
  The Rust projection builder accepts only the visible view. Its publication
  is addressed by exact projected bytes, with separate inventory and snapshot
  receipts for the owner. Missing prompts get explicit reasons. The generation
  29 export lacks identifiers for its 451 omissions, so it can only supply
  geometry and partial coverage. Do not use it as a production snapshot.
- With a fixed learner and donor, swapping hidden sentinels and lengths left
  the projection, decoded tokens and subsequent RNG unchanged across cache
  temperatures. The serial oracle distinguished the hidden mismatch and
  changed credit. The corruption, interruption and incomplete-source tests
  preserve unknowns. These checks cover the isolated inputs. Repeat after
  integration with completion and recovery ordering varied.
- For correctness only, run `python -m pytest -q study` here and the
  repository admission, provenance and visible-index groups. Synthetic
  fault injection uses a lock per test. The study runner uses one shared
  advisory lock across output directories. It records per-arm and preflight
  cgroup deltas, flags competing CPU and quota throttling, rechecks noisy
  pairs and keeps all receipts. With Rust compiling, an idle 300 ms negative
  control saw 0.896 other CPU seconds and was flagged. No performance
  inference uses this control. CPU pressure and bandwidth counters may be
  unavailable, and host-level interference can remain undetected.

On the locked release build the Rust runtime contract passed 13 cases.
The public study, admission and visible-index checks passed 32 cases using
two independent pytest workers. The stopped-publication replay and historical
receipt checks use external inputs. Ordinary tests do not require them.
For supplemental verification, pass the original ZIP directory and all
numbered source parts to `python study/verification.py`. Check the ID set,
part sequence and digests before consuming original bytes. The supplied
digest is an export receipt, not an independent full inventory replay.
The five provenance checks passed against the rebuilt Python extension.

## Universal matching on fixed inputs

The native range reader shares sealed pages across readers. A receipt binds
the projection and the binary format, and the supervisor checks the exact
digest before use. Each layout uses only its own required signed positions.
After any unanswered position, later columns can still disprove a row, but
the suffix is no longer sorted globally. Test every member of the remaining
range at those later positions. Emit explicit half-open spans for the rest.
An unanswerable origin position remains outstanding even if another known
position excludes the origin. The reader preserves the original prompt order.

Two readers compared the actual file against the independent direct scan
of 400,794 exported prompts using fixture SHA-256
`a3f89d0a5020120b6b8e718c0509a515044249f0f591a01ca7efe952271e103e`.
The 50,026,392-byte index SHA-256 was
`9fac3ae2e3509b56f9150f1be5efa512f22874c96dcbb8c162ff4c3c9fda6e02`.
Across the synthetic and archived panels of 64 queries each, all sorted
lists agreed (8,080 and 6,781 recipients respectively). They needed 5,552
and 5,526 distinct additional positions. These are recorded-output demands,
not measured WASM runtimes. The 451 omissions remain outside this export.

The verifier merges source streams by the next signed position, sharing one
frozen execution with the visible owner. A recipient stops at its own
first failure, unresolved position or authenticated end. The pre-offset
portion precedes the fixed prompt. Only pairs outside the prompt contribute
held-out weight. Tests exercise stale or missing originals, a main-only
source, a mismatch preceding the offset, sparse and short sources, different
stops, coalesced demands and a later call for an unverified sibling.
The independent per-recipient oracle agreed. This first fixed-input path
materializes the authenticated streams for the requested batch. Bounded
streaming and escalating budgets are covered in the
[full-source checks](#universal-evaluation-original-sources-and-worker-replay).

On the optimized Python extension, 32 admission, index, universal evaluation
and shared execution tests passed under two pytest workers. The native
runtime and worker tests passed 18 cases. Transport passed 21 focused
cases and recovery passed four. Killing a real worker during staging, before
commit, before acknowledgement or after acknowledgement left exactly
1,000 recipients after replay with one or three workers in the test publisher.
This tests the protocol. Production scheduling and durable training
publication still require their own recovery tests.

### Arithmetic decision

[Allowlist, proof, independent checker and measurements](proofs.md).
Out of 5,888 direct probes, 1,734 exhausted fuel and 297 of those returned
at four times the fuel. Conditional arithmetic gave 238 independently
replayed rejections, 185 of them still without a higher-budget return.
Ordinary execution remains the only active policy. The proof experiment
cannot populate a match set, reject a recipient or supply a verifier value.
All timing triplets triggered the isolation guard even after retry. A
separate idle control, five three-second intervals with no builds, tests
or comparisons, showed 1.4–23.1 ms of unrelated CPU including system
services and no throttling. Keep the conservative check and retain the
observations as diagnostics. No speed claim or adoption follows.

### Range and postings decision

[Exact panel, packaged workers and measured costs](comparisons.md).
Use shared sorted ranges. The packed comparison found a useful common
case. If both ends of a still-sorted column have the same value then
the whole surviving range has that value. One equality decides that
position. Apply this test only while the preceding columns are conclusive.
Probe common layout endpoints first, then favor positions hitting the most
remaining layouts and finally smaller absolute positions. Every query
still rechecks all required positions before accepting a row.

The packed endpoint implementation with the constant-column test used
34.7 µs median repeated CPU per query, against 52.4 µs in the same order
without it. The improvement held in all four clean paired repetitions.
One postings pair also cleared the guard. Eleven other groups remained
noisy after retry. They establish correctness and request counts only.
This includes the full native and database timings. No end-to-end
throughput change is inferred.

After integration, the same native builder and two-reader comparison
in `study/ranges.py` produced a 50,026,392-byte file with SHA-256
`eb0297c56dd1de2477e892ca6feafae1cbc9a95068fb9e09ed0d91b3efd1d250`.
All 128 lists still agreed. The selected order now needs 5,511 and 5,439
additional positions respectively, matching the packed comparison.

### Frozen bindings and reuse

A local fitted batch records immutable proposal IDs, keeps failed fits apart,
normalizes once per original binding and shares the selected execution
between origins. Origin score masks update the same complementary parent
pool used by the learner. The complete-set cache is scoped to the mapped
visible index and evaluation policy. An empty set is valid only after
coverage is complete. Each new origin still needs its own visible scores.
The verifier cache resolves each sibling against its own source stamp,
binding, rules, split and policy. A fingerprint collision cannot settle
a different key. A cache miss leaves the evaluation in control of the work.

The updated admission, index and retained-parent checks include an original
that diverges at 11,362. Its sibling reached all 11,364 positions. All
shared values were computed once. On a separate mixed case an invalid
pre-offset operation and a later fuel exhaustion left the third recipient
eligible. These are synthetic controls, not the five historical examples.

### Live guest and metrics isolation

The [archived replay](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/fitted.py) executes the 64 non-loop controls
in slices of seven new calls each. It checks the exact recorded answer
for each demanded index, every recipient against the row scan, and the
origin's full score after a warm repeat. It releases the first execution
owner before repeating. The new owner reuses the completed visible set
and still computes the origin. Each process has a separate cache and
shares only the immutable input files.

| Observation | Solo | Concurrent process 1 | Concurrent process 2 |
| --- | ---: | ---: | ---: |
| Actual cold guest calls | 6,719 | 6,719 | 6,719 |
| Origin positions | 1,280 | 1,280 | 1,280 |
| Additional positions | 5,439 | 5,439 | 5,439 |
| Recipients | 6,781 | 6,781 | 6,781 |
| Actual repeat calls | 1,280 | 1,280 | 1,280 |

All three full report digests agreed at
`9fe8060e4fef26e557a433a3cdb57b4c0a1210aa7f3d114e1b798c0df914fd67`.
These are correctness controls. No concurrent time contributed to a speed
estimate. A separate test checks the opposite case of two consumers
deliberately sharing one binding. The execution lock charges exactly one
of them per actual call. The visible-stage total stays unchanged when a
later verification consumes extra values.

A thousand identical 24-term sources produced a thousand eligible results
in 24 total guest calls, including the 12 origin calls. With completed
sets and verdicts available to a fresh owner, only the 12 origin calls
remained. One unresolved origin cannot delay a settled sibling. A
same-revision substitute inventory, changing source stamp or moving
inventory cannot earn a reusable result. An injected storage failure
after the first tentative write rolled the batch back. Retrying the same
slice returned both results without another guest call. This staged retry
is in-memory. Restart across process loss requires the durable work ledger.

### Verifier panel received

All three numbered parts matched the frozen membership. The canonical
`sources.json` SHA-256 is
`e27e7650e37fb7c2c7a685eb7ef22cefc7a4ae264ee338bbfcc9ce833c5a132c`.
The reader rejects a changed logical manifest, nonconsecutive part or
fragment numbers, a missing whole original and a wrong per-file digest.
Every one of the 811 selected entries had a visible projection. The 756
originals contained 2,364,666 ordered pairs. Every requested visible
index and value agreed with its source, including signed positions.
Seventeen files contained more than 10,001 pairs. The 55 remaining entries
are marked main only. No selected record was reported missing or in conflict.

Of the 410 reserved samples, 355 have an original file, covering 308 of
363 entries. Treat the other 55 separately in full-source comparisons.
This check used only input membership, integrity and prompt consistency.
No reserved program was evaluated against these files. Keep that boundary
until the candidate rules are frozen. The manifest binds the supplied
subset and does not attest to other corpus objects.

### Local checks to date

The locked release Rust workspace passed 104 tests. The full local
application run passed 720 ordinary CPU, 23 serial, one offline AMD
compilation and five Triton interpreter tests. The groups ran separately.
The first study run passed 20. After tightening counter isolation,
interrupted writes and input checks, the Rust workspace passed again,
97 focused application and 22 study tests passed together under two
workers, and the 22 study tests passed again after pinning the source
manifest. No device measurement or live learner activation took place.

### Timing isolation audit

A comparison needs both cgroup CPU usage and a throttling counter in
the preflight and every arm. Missing counters, resets or a process total
exceeding cgroup usage by more than one accounting tick leave its timing
unverified. Retain completed observations across resume. Observed CPU
interference or throttling still triggers a paired retry. The guard cannot
exclude activity outside the cgroup or contention below its resolution.

Rechecking the saved 100 index and 32 arithmetic preflights and arm
records returned exactly the original five eligible index groups and zero
arithmetic groups. No result above changed. The study suite passed all
29 tests with two workers. Existing measurement directories are pinned
to the original driver. For new comparisons use a fresh directory.

## Universal evaluation, original sources and worker replay

The new CPU path keeps one accountable owner per exact bound execution.
A worker may change between slices. Its reply becomes visible together
with the checks, work cursor and membership update. Replaying a received
proposal retains the original cursor, model version and lineage. Failed
fits have no selected binding. Learner draws reference a consumed membership
generation. Tests withdrew a sampled proof before the update, injected an
optimizer failure and restored a committed generation.

### Correctness and scale

* A visible miss at the origin left 1,000 eligible recipients. Both one
  and three isolated check processes finished with the same 36 guest calls
  across two programs. A separate mixed-length run interrupted after one
  completed recipient retained 46 calls and identical publication roots.
* The worker tests exercised a response larger than 64 MiB, reordering,
  truncation, a lost callback, a late epoch and interruption with outstanding
  input segments. The manifest and exact input checks precede commit.
  An actual SQLite full error on a bounded test database preserved the
  previous lease. With room for one work item, a second intake waited
  until the first drained. Corrupting the latest committed work object
  selected its predecessor. A separately authenticated completed check
  remained reusable, with 20 visible calls and one reused verdict.
* The five named historical witnesses for A317439 and A317440 all passed
  10,001 and failed at published index 11,362 after resume. Each had
  11,361 matched positions and zero weight. The correct expensive control
  reached all 10,003 positions including index 245,060.
* Two generated originals with 500,001 and 1,578,727 positions shared
  1,578,727 guest calls across 2,078,729 recipient comparisons, including
  one speculative comparison. Four restores at positions 10,001, 500,000,
  500,001 and 1,500,000 retained at most 21 pinned values per handoff.
  Each cursor used under 8 KiB and each owner snapshot under 64 KiB.
  Both reached authenticated ends with no term ceiling. These are observed
  sizes on identity controls and impose no serialized size limit.

#### Historical long-source replay

Use the [producing checkout](https://github.com/grugnog/oeis-learn/tree/245386b04a1d011b78bbe9e54faa7c2d012cf84d) for the commands in this block.
The [current quickstart](quickstart.md) uses generated sources.

```bash
OEIS_LONG_SCALE=1 python -m pytest -n0 -q -k replay_largest tests/test_extended_qualification.py
OEIS_LONG_REWRITES="$WITNESSES" OEIS_LONG_EXPORT="$ORIGINALS" python -m pytest -n0 -q -k five_pinned tests/test_extended_qualification.py
export RAYON_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
python specs/008-expand-program-discovery/study/scheduling.py "$PRIVATE/schedule"
python specs/008-expand-program-discovery/study/verification_comparison.py time "$PRIVATE/verification"
```

### Scheduling and source controls

Scheduling receipt `0b7580b4c83fd4015c9da00a9c1b453992c59987291d76f95a8ae2d0bd379e6c`
used the [driver and cache layout at a06bf2f9](https://github.com/grugnog/oeis-learn/tree/a06bf2f92c8880ffe6b160449fe05464372610b8/specs/008-expand-program-discovery/study).
It covered two reversed orders on a 99-entry panel. Each of the six controls
accepted 36 proposals in two waves, coalescing 18 into three executions
per wave. Each produced exactly the 74 expected entries and zero pending.
Cold work used 305 calls and 7,925 comparisons. Warm reuse reduced the
calls to 60 with 98 verdict hits. Clearing both caches repeated 305 calls.
Forced spill wrote 88,154–88,209 bytes. Peak outstanding storage ranged
from 14,081 to 24,329 bytes. Shortening distributed slices from 256 to
12 positions increased cold handoffs from 6 to 33 and maximum waiting
age from 8–11 to 63–64 scheduler ticks. Prefer a binding owner with
resumable handoffs and complete-result reuse. Leave finer partitioning
out of the foreground path. Both timing pairs and both retries showed
cgroup interference or throttling. Do not rank their throughput or use
the small synthetic save and restore clocks for capacity planning.
Full live arrival headroom remains unmeasured.

Verification receipt `15f0d05247381d90ea5a9bd696dcfe56588fec475f146b1fc38943fceef4d97c`
finished all 32 comparisons with no oracle discrepancy. Only the 24
pairs passing the preflight and every arm enter these medians. The other
eight still contribute correctness evidence. The guest, ordered prefix
and 256-position allowance were pinned. Each access trial had 245,060
source pairs. Cold means opening a new reader with uncontrolled OS caches.

| Controlled question | Usable pairs | Control median | Candidate median |
| --- | ---: | ---: | ---: |
| Python stream vs read-only pack including build | 2 | 1.359 s | 1.153 s |
| First read | 4 | 0.700 s | 0.202 s |
| Warm repeated reads | 3 | 1.900 s | 0.663 s |
| Concurrent readers | 3 | 1.353 s | 0.458 s |
| Fixed vs rising, cheap | 2 | 0.624 s | 0.618 s |
| Fixed vs rising, expensive | 3 | 0.578 s | 0.802 s |

The mapped format merits consideration for repeated bulk scans. The
Python access trial cannot establish a gain over the Rust reader, which
authenticates a directory once per immutable object and checks the exact
ranges on reopen. Retain the direct Rust reader without a second corpus
copy unless measured application traffic justifies one.

On cheap inputs both budgets used 11,361 calls and 21,240,138 fuel.
On expensive inputs the fixed policy parked five, qualified zero and
used 9,986 calls and 114,203,311 fuel. Raising the allowance after
20, 1,000 and 10,000 ordered matches qualified three, determined one
additional outcome and parked one, with 9,993 calls and 853,859,679
fuel. Keep the 16M base, 4×, 16× and 64× retry ceilings for this
implementation. Visible scoring never borrows a larger budget.
Unresolved work stays explicit.

On the expensive panel ordered, bounded lookahead and geometric variants
all used 9,993 calls. Their recipient comparisons were 13,070, 13,124
and 13,100. Sparse observations cannot fill prefix gaps. With equal
outcomes and no call savings, keep ordered verification. Retain the
sparse primitive for explicit observations while testing this decision.
Physical memory traffic counters were unavailable in this VM.

## Stopped-state migration and maintenance

The frozen predecessor recorded d3454acb67ddc0fb469219b53b1eb2dabb5c844d.
Its five historical events yielded four proven bindings, three structures
and one current entry. One incomplete audit remained for review. Migration
retained one pending fit, cleared one stale draw and restored model version
2. A subsequent CPU page on NEW drained work, advanced to version 4 and
sealed that version. The source manifest still matched every original
byte. A separate copy of OLD opened using the predecessor build at
generation 2 and version 2, with the original pending draw and fit.
The restored training signature was
`516885d627266c3b695512fa675aa31d2304a146e744758dd3074354155fb5cc`.
This checks rollback mechanics on the frozen fixture. It does not
estimate a full workstation archive migration time.

Review tests cover a submitted request to a live owner, pause, lowered
byte availability, resumed scheduling, cancellation with a leased reply,
missing inputs, staged simplification and a second unchanged pass.
Replaying an already committed review added no guest calls or credit.

### Ownership, changes during review and first-save recovery

Stopping a real check process with SIGSTOP before its first reply
reproduced a transport timeout which had been propagated as a fatal
application error. The revised transport retires that process, leaves the
last published cursor intact and reschedules only the outstanding slice.
With a seven-position quantum the replacement completed all 241 positions
in 241 calls, with exactly one timeout and one eligible entry. A separate
parked check resumed at the exact missing position when a larger allowance
became available. In the absence of a first durable commit, a restarted
trainer retains the uncommitted work image separately under the publisher
lock. It cannot pair uncommitted membership with fresh weights.

The review service rotates entries before alternatives and prioritizes a
capped audit with a confirmed longer source. A fixed watermark bounds a
finite pass. The follow service takes new rows from the activated epoch.
Lowering a budget below the current staging cost preserved the waiting
identity. A delayed reply after a newer membership change produced one
stale disposition and no change to the newer roots. The per-review cost
report accrues actual worker calls, fuel and comparisons in the publication
transaction. Live staging yields to the trainer between batches. The
offline runner drains a finite simplify-only pass even without a lease.
Two successful reviews of the same input left zero stale items in the
qualify preview. One missing item remained explicitly unavailable.

## Operational integration before selection

Regular monitoring reads the current training view, incrementally counts
membership events and uses committed optimizer usage counters. The test
compares a warm report with an independent recount and with the next
restored report. The short CPU profile exercised four checks, 88 pair
comparisons, 48 merged positions, 68 verifier calls, two new alternate
entries and four consumed examples. Both publications restored. The
portable summary rebuilt from the archive after removing its state.
Detailed collection added SQLite, handoff and fuel distributions without
changing the discovery totals. This smoke test establishes instrumentation
and recovery, with no claim about sustained throughput.

The [chronology audit and controlled transfer fixture](related-evidence.md)
separate prior exposure from retrieval quality. A live refit of a donor
for 3n + 4 produced a fresh independently checked binding for 5n + 2.
An earlier writer, membership root or prompt invalidates dispatch. The
[rewrite registration and survey](rewrites.md) describe the frozen limits
and comparison rule. The [subsequent maintainer decision](rewrites.md#follow-up-decision-before-convergence)
updates the current selection and adds runtime guards.

### Read-only replay and possible extensions

The current replay command originally opened the predecessor database.
It now uses the same generation-pinned publication reader as listing,
validates the visible projection again and verifies the saved program
without simplifying it or consulting the training cache. A fresh reader
reproduced all 261 positions of an alternate entry and a second recipient's
mismatch at ordinal 260. Every saved file retained its modification time.
An absent generation is rejected.

The authenticated source scan carries a successor index only when the
domain, main entry, spacing and end support it. A separate worker observation
can share one prediction across identical inputs and recover a saved
prediction when the binding and source agree. Unsupported or failed
predictions cannot change qualification. The projection follows withdrawal
and conflict events, with an independent offline recount. Four predictions
survived both predecessor migration and a second current activation. The
24 archived fits used to initialize the warm controls issued 100,223
qualification calls across 425 slices and 24 separate extension calls.
All 24 completed without an invalid assignment.

A second rehearsal invoked the actual profile controller on a disposable
generation 2 CPU save. The system-only window requested five seconds with
fixed workers 1/1/1, verified generation 3 on the copy and emitted a 32 KiB
review marked limited. The system and ordinary suite were busy concurrently.
Use this rehearsal for compatibility and isolation only.

### Integrated CPU validation before selection

At `585b2246` the release extension and the CPU commands used Python
3.12.14 with the versions in [baseline and inputs](#baseline-and-inputs).
The Rust suite ran in the locked release profile with a single build job
and the same compiler fixture as CI. Serial tests, offline compilation and
kernel interpretation ran as distinct processes. Treat their clocks as
test diagnostics only. The comparison scripts have a separate exclusive
measurement interval. No run with pytest, compilation or the reserved
rewrite checker active contributes to a throughput ranking.

```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export RAYON_NUM_THREADS=1 POLARS_MAX_THREADS=1
cargo test --locked --release --workspace -j1
export OEIS_TEST_COMPILER="$CARGO_TARGET_DIR/release/examples/libnative_compile_gate.so"
D=specs/008-expand-program-discovery/study
python -m pytest -q -n 2 --dist=worksteal "$D"
python -m pytest -q -n 3 --dist=worksteal -m 'not hip and not (serial or triton or triton_jit)'
python -m pytest -q -n 0 -m 'serial and not hip'
env -u TRITON_INTERPRET python -m pytest -q -n 0 -m 'triton_jit and not hip'
TRITON_INTERPRET=1 python -m pytest -q -n 2 --dist=worksteal -m 'triton and not hip'
```

* The two release Rust builds each passed 125 tests with zero ignored.
  The initial study group passed 46 tests. The first parallel regular run
  passed 819 and failed four. A complete-dictionary assertion omitted fuel
  and retry counters. Three hand-built owners lacked fields used by the
  new intake path. The updated tests check the new fuel and retry fields
  and set up the same worker state as their intended comparisons.
* All 23 serial, one offline AMD compilation and five interpretation tests
  passed. No HIP test entered these groups. A 153-test repeat covering all
  four fixture failures, current publication, migration, monitoring, profile,
  original sources, worker integration and the study passed on two workers.
  A separate test checked historical-generation replay and a fresh failure
  at ordinal 260. The new proposal-size round-trip and normalization tests
  passed together. Test counts for repeat groups overlap.
* The 30-second controller exercise on a fresh copy of the small CPU save
  admitted 1,450 fits in 861 groups, completed 204 groups and ended with
  709 pending, up from 52. All 657 additional groups were accounted for.
  The observed workload had three catalog entries, one check worker and
  concurrent CPU activity. Worker slots and throughput on a workstation
  cannot be inferred from that window. The 422 stored origin rows sampled
  during collection averaged 5,039 bytes. This motivates a separate
  lossless storage comparison.

## Work ownership, sampling and retention

The c2eab15a CPU release and the overlap study committed at 41dd57d5 used the same library thread limits as above,
one Rayon thread and CPU affinity 0–2. With other builds, test runners and
the rewrite survey paused, run each foreground command on its own.

```bash
taskset -c 0-2 python study/store_controls.py "$PRIVATE/store"
taskset -c 0-2 python study/intake.py "$PRIVATE/intake"
taskset -c 0-2 python study/overlap.py "$PRIVATE/overlap"
```

Storage receipt `78beaccbed8d7a721af1e570dd4438c7e4d7ba131fcc6be45ba33c16b7b86034`
retained all 20 timing pairs, four seeds per question with alternating orders. Numbers below
are arm medians. Neither the CPU clock nor filesystem traffic measures
physical memory bandwidth or the workstation's unified memory pressure.

* On four frozen inputs the joint owner and independent reader reached
  all 32 entries. Guest calls fell from 4,080 to 274. Inclusive elapsed
  times were 391 and 335 ms respectively. The restricted four-extra
  simulation took 107 ms for only 17 entries. The joint arm wrote more
  filesystem bytes (5.09 MB vs 0.98 MB independent). These are short
  synthetic panels with different persistence requirements.
* Six eight-example updates from 24 offered entries consumed 48 examples
  in every arm. Cycling covered 24 distinct entries compared with 23
  for independent entry draws. The highest entry share of weighted mass
  fell from 10.70% to 5.49%. Total weight changed from 11.075 to 11.079
  with median masses by family of 2.38/2.90/2.77/2.98 and
  2.65/2.74/2.80/2.89 respectively, under the unchanged full-source gate and held-out formula. Average
  log probability on unseen offsets changed from −2.815 to −2.820.
  Over six updates the coverage benefit supplies no evidence of a
  learning gain. Keep the ordinary entry sampler without adding a second
  checkpointed draw state.
* Batched Rust normalization gave equal ordered receipts across all
  seeds. Median preparation fell from 46.83 to 37.38 ms for 151,224
  source bytes. Whole-arm times were 77.40 and 64.14 ms. This bounds
  an isolated conversion opportunity. It does not establish the cost
  of waiting for a batch on the live proposal stream.
* One transaction for 128 updates reduced time spent beginning writes
  from 3.33 to 0.09 ms and elapsed update time from 360 to 8.27 ms
  on the native representation. Keep atomic grouped publication.
  There was one writer and no competing writer lock benchmark. Inline
  vs native GC took 242 vs 231 ms. Native alone showed little overall
  gain (355 vs 362 ms). Keep the existing native representation with
  no new traversal layer. An incremental save used 476,064 bytes vs
  2,495,232, but required a 2,490,368-byte parent. Save/restore fell
  from 8.30/3.01 to 2.98/2.47 ms. Avoid another recovery dependency
  without a representative chain and corruption test.
* For 1,024 proposals with half the inputs drawn from eight repeating
  executables, exact round trips took 5,203,968 bytes in JSON,
  3,366,912 with rewrite interning and 1,810,432 with low-level
  compression. Write/read times in ms were 122/195, 133/313 and
  182/208 respectively. Compression saves about 65% of this component
  at a write cost. Existing withdrawal and review queries read fields
  directly from the JSON. Retain queryable lineage pending a measured
  design for indexing those fields. Do not project the file sizes
  directly to a mature save.

Intake receipt `a1508cf5117631bba9584ada48793e064a0fcaa145579ab1af533036332222b3`
retained both reverse orders. One fast, one solver and one check worker
processed four real submissions through training, publication and restore.
The restricted implementation verified 12 of 32 eligible entries. The
new path verified 32 with 518 calls and 3,696 indexed comparisons.
Both consumed eight examples, completed one update and restored the
same per-arm membership, learner version and learning RNG with no pending
work or worker failure. Active time rose from 1.01 to 3.68 s. Setup
fell from 1.13 to 0.10 s, and some startup work falls inside the drain.
Inclusive elapsed rose from 2.56 to 4.22 s. Save/restore times were
104/269 and 104/272 ms. The result quantifies the wider coverage cost
on a small fixture. It does not attribute the difference to the index
or establish sustainable arrivals.

### Pressure during learner work

One deliberately isolated attempt at a 30-second system window on the
three-entry fixture completed its private save. The cgroup nevertheless
showed 0.775 s of CPU beyond reported child and coordinator consumption.
Keep the counts and exclude the timing. One check worker took in 2,523
grounded proposals as 1,725 groups. Another 972 fits failed before intake.
425 groups completed, leaving 1,449 pending from 149 at opening. The oldest
age rose from 155 to 2,395 ticks. There were 219 checks with 196 reuses
and 247 checks pending. No worker loss or unresolved fuel failure was
observed. The backlog is durable. A real accelerator can change the
relative pace of learning and replies.

The old measurement clock started after a check had already waited in
the durable queue. A deterministic test now includes the entire 30 ms
foreground interval, a fresh 2 ms after interruption, no paused review
time and no offline time. Sizing drops the observer when settled unless
detailed handoffs are requested. The affected worker and ledger group
passed 90 tests.

The intake allowed just one check per seat even though the native scheduler
can dispatch eight. The overlap study froze 128 arrivals in 16 waves,
16 repeated checks and 112 misses. Each wave includes an eight-example
optimizer update on a fixed training snapshot. Across four seeds and
their retries every configuration finished all 128 groups, consumed
128 examples, checked 16 recipients, kept the same eight eligible entries
and drained to zero. At the last learner update the one-item window still
had 101 groups outstanding. Four items left 18–40 pending. Eight left
1–3. Peak observed age fell from 129 to 17 ticks. All timing pairs
showed other cgroup CPU in at least one arm. Use the queue counts only.
Receipt `68f4b0488cc3b7e028ff41c71fdd490eb6a3df22975b57197537b31e53c9b349`.

Stage one native batch per seat for the integrated check. This bounds
outstanding handoffs without limiting total coverage. A real process
restart with eight leased and two waiting recovered ten distinct verdicts
exactly once. Revert the dispatch multiplier to one if servicing long
owners in a batch delays unrelated work. The intake pressure check now
reads only count and bytes between reports.

## Simplification, transfer and proposal decisions

* [Rule evidence](rewrites.md) and the [aggregate receipt](rewrite-receipt.json)
  cover eleven frozen trials on 128 representative and 410 reserved
  bindings. All 18 available representative windows agreed. The reserve
  contained 189 changed trials. Of 172 available windows, 159 agreed and
  13 remained inconclusive. The 350,311 published positions included
  84,482 dual exhaustions. A literal interaction recovered 347 values
  across four still-inconclusive windows. Missing inputs and unresolved
  windows prevented promotion under the original frozen decision. This
  established no donor advantage. See the [follow-up](rewrites.md#follow-up-decision-before-convergence)
  for the revised selection and automatic paired checks.
* [Transfer evidence](related-evidence.md) distinguishes verified gains
  from rank. Across two chronological cuts the existing donor found two
  entries on each. Shape found three and two, with the extra gain confined
  to scale. The live shortlist found one other-entry gain on each cut
  and lost a useful donor. Neither adaptation gained a verified entry.
  Keep learned channels for inspection. Keep the incumbent live donor.
  Four of eight pairs supported timing.
* [Fitting and allocation](policy-evidence.md) reproduce both fitter
  placements on archived and visible-only generated requests. The
  accepted entry sets were the same with no clear general-solver
  reduction. Keep fast fitting then Z3. In the preliminary mature
  screen, 17 of the 21 extra first admissions with related refits
  recovered targets given perfect parents. Among the three unseeded
  targets, related and control recovered the same two IDs across
  four seeds, with seven and three occurrences at 272 attempts each.
  Neither arm recovered one by 40 fits per seed. Neither attempt at
  mature timing passed isolation.
  Cold-start protection worked. Neither a maturity switch nor a new
  mutation rate is justified yet. Keep the current defaults.
* These are separate controlled comparisons with the common evaluator.
  No optional combination established a gain robust enough to change
  the live policy. The shared owner enables exact coverage despite the
  larger intake cost. Complete proof and separate training membership
  remain mandatory. Keep the most promising challengers reproducible
  through selection. Neither the small-panel fit counts nor held-out
  scores predict sustained learning yield.

## Operational rehearsal on a migrated save

The [CPU quickstart](quickstart.md#end-to-end-validation) used the
stopped fixture above and an independently sealed destination. The first
trial and its fresh-process continuation each requested 60 active seconds.
The fixed run started at the same migrated publication with explicit
comparison enabled. Counts are cumulative within a copy. The runs
overlapped correctness tests. Do not compare their speeds or yields.

| Copy | Workers | Save | Model | Fitted / failed | Groups / completed | Pending groups | Checks / pending checks | Used examples |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Auto | 2/2/1 | 2 | 270 | 514 / 211 | 461 / 320 | 141 | 152 / 55 | 268 |
| Auto resumed | 2/2/1 | 3 | 425 | 847 / 342 | 768 / 567 | 201 | 301 / 80 | 423 |
| Fixed, paired | 1/1/1 | 2 | 129 | 209 / 98 | 186 / 84 | 102 | 18 / 4 | 127 |

Group intake minus completion equals pending in all three cases. The
fixed save included 98 ready and four leased groups. All other pending
groups were ready. No parked work, exhausted checks, worker failures,
losses or proposal deferrals were reported. Each monitor stream showed
the active bands and one eligible entry. SHA-256 inventories of the
original save and catalog were unchanged. The full-source review on an
independent copy completed five items using 128 guest calls over nine
slices. The unchanged repeat completed zero items and issued no calls.
The CLI replayed four records for A000001. Combined and program-only
queries worked. Asking for A000002 outside this catalog correctly failed.
The three-entry fixture supplied a real unsolved query for A000003.

The CLI score probe initially tried the old archive after migration.
Sharing the committed CPU learner reader with related search preserved
both the full weight digest and the A001477 probe exactly across format-6
generation 2 and new generation 1. Seven model and query tests passed.
Two hand-built review tables lacked the matched prefix field used in
priority ordering. The tests now use the migration schema and its
indexes. The 14 affected migration and review cases passed.

### Final local matrix before selection

The full regular repeat first passed 843 cases and failed the two
review fixtures described above plus one subprocess import that exceeded
20 seconds while other CPU work was running. Keep the original timeout.
After the schema fix, build a clean installation from
`1c7c1908ce53abf5945fa34b4a8fa045024fedca` and run the study and
regular groups consecutively, with no other test processes or builds.
The wheel SHA-256 was
`e5cda8363d4b32b5934b173ab50bd8239d3cc134bc57ac333a3363f5b228570e`.
The clean environment reused installed Python dependencies. The package
and extension both came from the wheel. Run the following from the
repository root with an empty wheel output and the CPU dependencies
already installed in the test environment.

```bash
export OEIS_CODE_REVISION=$(git rev-parse HEAD)
maturin build --release --locked --compatibility linux --out "$DIST" --interpreter "$VIRTUAL_ENV/bin/python"
uv pip install --offline --no-deps "$DIST"/oeis_learn*.whl
cp tests/test_installed_guest.py "$DIST"
(cd "$DIST" && env -u PYTHONPATH -u LD_LIBRARY_PATH OEIS_EXPECT_REVISION="$OEIS_CODE_REVISION" python -I test_installed_guest.py)
```

The standalone installed check passed. With the commands in
[integrated validation](#integrated-cpu-validation-before-selection)
the final study passed 53 and the regular installed group passed 846
including the clean-process case. The separate serial group passed 23,
the offline AMD compiler passed one with a Triton FP-fusion default
warning and the interpreter passed five. The two HIP-only tests were
excluded. The Rust sources are unchanged since the 125-test passes.
No timing inference uses any of these intervals.

## Workstation decision

**One question depends on the workstation.** Can a full native batch per
check worker and automatic sizing service the new foreground queue while
the HIP writer and optimizer share memory bandwidth with CPU checks?
The result can change the dispatch depth and the way the producer slows
when checks fall behind. It cannot justify dropping obligations, changing
credit or selecting a new solver.

* The [overnight baseline](measurements.md) settled at 2/12/12 workers.
  At roughly 1,199 submissions/s about 86% of check capacity was
  assigned, including waiting. Earlier [workstation comparisons](../007-optimize-discovery-throughput/results.md)
  also found high cross-target service demand. Both used restricted
  coverage. They cannot show the cost of today's wider queue.
* The CPU controls demonstrated correct restart and less outstanding
  work with deeper batching on short owners. Real CPU runs also showed
  backlog growth. A small CPU catalog and CPU-only decoding cannot
  settle the balance on Strix Halo. There is no device choice left
  for arithmetic, qualification ordering, offline retrieval or fitting.
  There is no need to repeat the writer competition or run a long
  discovery-yield study.
* Request one [system pass](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/quickstart.md#single-workstation-check-before-selection)
  with 75 s warmup including worker settling where possible and 90 s
  of measurement. Budget **2.75 minutes of scheduled windows, zero HIP
  minutes used locally**. Startup, extra settling and shutdown depend
  on the machine. Duration is an observation target. Use the first
  settled sample as control and check the end of the same window on
  the same private input. This is an absolute capacity and compatibility
  screen. It has no second HIP arm or claim of relative speed.
* Verify the build, profile identity, source seal, device, effective
  writer, split, generation advance and clock segments. Reconcile
  arrivals, failures, groups completed, pending change, oldest age,
  ready vs leased work, pending recipients, deferrals and losses.
  Compare worker occupancy and CPU pressure with GPU busy, proposals
  and optimizer updates. Persistent growing age with saturated checks
  argues for earlier pacing. Growing ready depth with idle seats points
  to dispatch or publisher stalls. Stable depth with active learning
  supports keeping the current batch. If little work overlaps, retain
  the observed limits and leave the question open. No utilization,
  elapsed time or yield threshold invalidates a completed observation.
* The private seed contains the stopped model weights and current
  catalog projection. It deliberately starts without old examples,
  parents, optimizer moments, in-flight work or historical review. It
  measures startup overlap after automatic sizing and cannot estimate
  mature archive growth, live migration time, sustained yield or
  effects of repeated saves.

### Controller rehearsal

On the CPU fixture an interrupt during measurement produced exit 130
and a valid 2,456-byte review. Repeating the command ran attempt 2
from the same seed. The next invocation reused that attempt. The reader
verified the 42,575-byte archive, including the interrupted history,
source seal, CPU split 2/2/1 and generation 1 to 2. During the short
window 61 groups entered and 72 completed, bringing the pending count
from 70 to 59. There were nine optimizer updates and zero worker losses.
The profile was correctly labeled limited. These observations overlap
the CPU suite and carry no timing claim. The review contained aggregate
assignment counts, no bound programs, weights, local paths or databases.
The mount test exercises the read-only source and catalog, private
destination, revision and image pinning and changed-build rejection.
No HIP image or device was available for local execution.

A final run on the installed 1c7c1908 wheel with no other test jobs
verified generation 2 again. The 41,807-byte review passed the bounded
reader and redaction check. Its eight-second target window recorded
582 proposals, 430 fitted arrivals, 322 new groups, 273 completions,
175 recipient checks, 48 updates and no worker loss. Pending groups
increased from 129 to 178. Both this increase and the earlier decrease
reconcile exactly. The direction is sensitive to the CPU workload and
window. Neither count projects to a settled HIP rate.

## Guarded simplification before convergence

The [follow-up comparison](rewrites.md#follow-up-decision-before-convergence)
isolates the four additions from changes the previous 27 switches already
produce. In 18,800 exploration records, the new combination shortened
2,144 selected programs by 60,000 writer bits in total. In the 410-row
reserve it shortened 74 by 2,442 bits. These are potential reductions
before runtime fallback and independent qualification. All seven available
representative windows agreed. In the reserve, 63 agreed and three exhausted
fuel on both sides. No available window gained or lost an answer or changed
its value. Missing recipient files and unresolved searches prevented
certification of any complete binding offline. No result here
estimates donor gains, steady-state yield or elapsed training speed.

The current path compares changed matches, staged re-simplifications and
combined review jobs. Pure training misses compare the inputs used to rule
out recipients. An operator can extend these checks to the full origin.
Replaying the A015936 loss under its recorded limits restored the original
without disabling unrelated uses. Deliberately introduced semantic errors
withdrew dependent claims. A test mixing a recovered value, a lost return
and a wrong integer reproduced all three from the same archived comparison.
The saved counters distinguish training, maintenance, cached evidence and
overlapping rules. See [monitoring and replay](../../README.md#track-and-replay-simplifier-failures).

### Local validation

The optimized Rust workspace passed 127 tests. The ordinary Python and
study group passed 908 tests on two processes. The additional mixed-outcome
case passed separately after that group had already collected its inputs.
The 33-test focused repeat included that case, migration, a training save
and restart, both review modes, cancellation, cache reuse and replay. The
serial group passed 23 tests. The offline AMD compiler passed one test
with the existing Triton FP-fusion warning and the interpreter passed
five. These cover all 938 CPU-capable cases in the 940-case collection.
The two device-only tests were excluded. These checks used private test
directories alongside the deterministic comparison. No timings were ranked.

The installed package from `dc4c6981a1376e6d471f85a1d3aa979963eb6715`
reported its expected revision and all 31 switches. The wheel SHA-256 was
`0fa8ba31514604ee9c6bcfa23bec1c2c59fae5adecd1c7bdf2ba4616d1215b61`.
The standalone guest check and clean-process model comparison passed.
Rebuilding the portable profile from its ZIP recovered five paired
comparisons over 216 published positions, four independent recipient
checks, two eligible entries and no pending work. The existing short
device profile can report the additional work. No new device trial is
needed for the rule decision.


## Convergence review

See [the dispositions for T165–T256](convergence.md) for the additional
recovery tests, retry paths, storage and reporting measurements, and
format boundaries. The [original-input checks](rewrites.md#convergence-check-of-actual-original-inputs-t175-and-t196)
supersede use of the incremental simplifier result as evidence of direct
agreement. The [revised policy evidence](policy-evidence.md) separates
targets with and without archived answers supplied to the search. Neither
these CPU checks nor the [live retrieval measurements](related-evidence.md)
support changing the default allocation or claiming device acceptance.

## Paired arrivals and scheduling controls

The [public CPU controls](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/quickstart.md#fixed-input-evaluation) at
[65c3299a](https://github.com/grugnog/oeis-learn/commit/65c3299a)
ran sequentially on the release extension with no other tests or builds
scheduled alongside them. Each study also checked for host interference.
These are sensitivity tests of fixed fits. Neither includes a learner,
a device, nor a memory traffic counter.

### Paced arrivals (T240)

**The durable evaluator built a longer queue and took longer to drain it
in every pair.** Both designs reached the same recipients, delivered the
same result per input and agreed on every expected verdict. A single
service slot could not keep up with even the lightest burst of arrivals
in this panel. This result warrants checking whether real workers can
keep up with the HIP producer. It does not establish sustainable capacity.

Study `ac0cfa84663a9a3315618adaebaf0f98df921ae27bb8b68e9157a499dc23a9d5`
used two orders (seeds 8 and 19), an intake limit of 12 and 36 arrivals.
The same six inputs repeat, including duplicate bindings, an origin
miss, a sparse source and a slow loop. The rates are synthetic. The
591/s estimate is based on the overnight count. The burst releases 32
at time zero and four at 54 ms. Compilation was warm and simplification
off. Each warm arm first processed the panel outside the clock, retaining
its own cache and six prior unresolved items.

Each arm accepted 36 fits, completed 30, recorded 168 checks and drained
all runnable work with no pending recipient checks. Six loops exhausted
visible fuel on a distant layout. They remain unresolved. The owner
verified that the parked count survived save and restore outside the
timed interval. The independent evaluator uses an in-memory queue and
complete-result cache, with no durable publication. The owner's time
includes scheduling, ledger writes, publication and per-slice observations.
The difference cannot be assigned to a particular component.

The table gives ranges across the two clean observations per arm.
Three more pairs recorded competing CPU activity and were repeated.
Each saved series samples intake and service boundaries. Backlog at the
last release uses the last preceding sample plus arrivals due by that
release. Outside counts those still awaiting admission. Age is the peak
age of the oldest waiting or active arrival. Drain runs from the last
release until no runnable work remains. Pressure counts intake attempts
that left work outside, so it depends on service granularity.

| Release | Cache | Arm | Backlog | Outside | Age ms | Drain ms | Pressure | Total ms |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 295.5/s | cold | owner | 35 | 23 | 859–875 | 869–884 | 48 | 988–1003 |
| 295.5/s | cold | independent | 27 | 15 | 201–205 | 197–202 | 20 | 316–320 |
| 295.5/s | warm | owner | 34–35 | 22–23 | 721–786 | 733–801 | 46 | 851–919 |
| 295.5/s | warm | independent | 21 | 9 | 140–151 | 136–148 | 14–15 | 255–266 |
| 591/s | cold | owner | 36 | 26–28 | 945–981 | 961–997 | 48 | 1020–1056 |
| 591/s | cold | independent | 33 | 21 | 260–274 | 259–273 | 21 | 318–332 |
| 591/s | warm | owner | 35 | 29 | 838–843 | 848–857 | 47 | 908–917 |
| 591/s | warm | independent | 27 | 15 | 185–193 | 183–191 | 20 | 243–251 |
| 1,182/s | cold | owner | 36 | 35 | 858–900 | 875–915 | 49 | 905–944 |
| 1,182/s | cold | independent | 34 | 22 | 281–287 | 280–286 | 23 | 310–316 |
| 1,182/s | warm | owner | 36 | 35 | 774–776 | 787–789 | 47–48 | 817–819 |
| 1,182/s | warm | independent | 33 | 32 | 207–215 | 207–214 | 20 | 236–244 |
| 32 + 4 | cold | owner | 36 | 24 | 826–873 | 824–876 | 50 | 878–930 |
| 32 + 4 | cold | independent | 33 | 21 | 266–308 | 249–300 | 24 | 303–354 |
| 32 + 4 | warm | owner | 36 | 24–36 | 765–817 | 766–822 | 49 | 820–876 |
| 32 + 4 | warm | independent | 27 | 15 | 200–205 | 185–194 | 24 | 239–248 |

### Scheduling and sharing (T244)

Study `37d723c3695bee240e5ded18c91cb389fd20dad7857e9811be704d34820b23c2`
reversed six arms across two seeds. Both orders and their retries saw
other CPU activity or throttling. Retain counts only. All six controls
delivered the 36 proposals in two waves of 18 and recovered exactly the
74 expected entries, the model seed and zero pending obligations.

* Each wave checked 98 recipients. Cold execution compared 7,925 pairs
  with 305 guest calls (299 with shorter distributed slices). Reuse
  avoided all pairs and guest calls on the second wave. Isolating the
  index, execution pages and published verdicts brought the second wave
  back to 7,925 pairs and 305 calls with zero reuse.
* Forced staging sent 120,512–120,553 bytes through the production file
  path per run. Counts matched the bytes received. The other arms staged
  nothing.
* With three workers, switching the cold slice limit from 256 to 12
  positions raised handoffs from 6 to 33 and peak age from 10–11 to
  64–65 scheduler ticks. Across all arms the sampled peak outstanding
  ledger size was 14,543–27,912 logical bytes, excluding storage overhead.

Keep cross-wave reuse and the ordinary slice size pending the
[workstation check](#workstation-decision). No wall-time ranking or
device acceptance follows from this control.

## First HIP worker profile and storage failure (T142, T257)

The bounded reader and offline rebuild verified the single system pass
at [25c1f2ab](https://github.com/grugnog/oeis-learn/commit/25c1f2abe4ada1a568afb8a47b8ab3143ec95a64).
The ZIP SHA-256 was
`a99376adaab68bcda6b1c04646ff7a9a073d31175f7277669daaa391b3641019`.
Profile `f09cfa111e055f7c836ce23f70e235471d1a250bb7424bfae8a514d46b5389e7`
used gfx1151, the reference writer without fallback, full matching
and automatic 2/12/12 workers. Attempt 1 verified the source and saved
private generation 2 from generation 1 with zero worker failures.
Requested 2.75 minutes. Warmup took 78.12 s and measurement 91.82 s
(2.83 minutes together). The recorded attempt took 2.98 minutes through
sealing, excluding setup. The single 19-report interval supports a
capacity decision. It supplies neither a paired speed comparison nor
a mature archive yield estimate.

| Observation | Result |
| --- | ---: |
| Submissions / optimizer updates | 1,733 / 27 |
| Fitted arrivals / new groups / finished programs | 1,074 / 629 / 5 |
| Check worker service, first 25.63 s / last 61.04 s | 50.0% / 2.9% |
| Pending / runnable at endpoints | 113 → 738 / 98 → 95 |
| Parked / parked for storage at endpoints | 15 → 643 / 0 → 628 |
| Logical execution bytes | 127,005,023 → 134,217,727 |
| Oldest age in ticks / pending recipient checks | 20,002 → 44,625 / 70,388 → 73,908 |
| Check worker replies / accepted slices / pressure events | 12,007 / 5,794 / 6,213 |
| Coordinator result handling, wall / thread CPU | 88.14 s / 12.06 s |
| Full comparison positions / qualification pairs | 1,454,462 / 26,896 |

The queue change of 625 equals 628 more parked and three fewer runnable.
The first report already contained eight entries, with no new firsts
during measurement. The input and terminal group counters leave a
one-group difference from the queue change. A replacement can split
into multiple originals. The old archive lacks that transition count.
Mean sampled GPU busy was 0.62%. At least 113 GiB RAM and 318 GiB disk
remained free. The 128 MiB execution limit stranded even short work.
The cgroup recorded 29.93 s of full I/O pressure across the sampled
90.88 s. This overlaps other clocks. It cannot attribute coordinator
wait time to specific SQLite calls.

On the same implementation, a local 300-position identity with a
5,000-byte execution limit held 4,949 bytes. Eight unrelated simple
programs completed alone, but none completed behind that owner. A retry
on the same save and budget left all nine parked. Allowing more space
and retrying completed all nine. Tracing just the eight arrivals gave
24 versus 226 syncs on the working database WAL. The earlier pressure
test had increased the allowance at restart and missed this case.

**Hold acceptance.** Fix progress locally, preserve full coverage and
repeat only the one short device interval to check actual overlap.

## Restoring progress under storage pressure (T258–T265)

### Storage, admission and restart

The working database holds tentative work between publications.
Recovery installs a digest-checked work image and its matching learner
from a sealed generation. An unsealed tail cannot advance training after
restart. Only this working WAL now uses SQLite NORMAL synchronization.
The checkpoint files, publication records, directory barriers and review
inbox retain their existing durability. A crash before sealing can lose
work since the last generation, as before.

The execution store writes through to shared pages. The 128 MiB setting
now guides reclamation. Live bindings can exceed it. Sweeps remove
unused owner links in groups of at most 256 and idle pages in transactions
of at most 32. If the active working set alone exceeds the target, the
next scan waits for another eighth of the target in net growth. This
limits competing scans. Finished links may remain until the next sweep.
While over target, defer new proposals once one waiting verification per
seat can refill the pool. Existing admission bounds and scheduling still
apply. Leave unfinished recipients and their exact execution keys intact.

Each reader can retain 8 MiB of charged decoded data. This covers the
backing bytes, payloads and an estimate for entry overhead. It excludes
the current working pages, SQLite buffers and allocator overhead. The
cache verifies identity, bucket, seal and exact stored bytes even on
a hot hit. Independent workers still coordinate through the binding
claim. A miss reads the shared answer before invoking the guest.
Serialization and sealing happen outside the short writer transaction.

Actual SQLite capacity exhaustion suspends a lease without repeatedly
halving it. Intake stops and the coordinator attempts to save. Free space
before using `--retry-verification`. A full filesystem can also prevent
the exit save. The last sealed pair remains the recovery point. A large
handoff still uses staging and the existing slice reduction path.

### Local controls

* With the identical 5,000-byte setting, the 300-position owner reached
  19,022 logical bytes and completed. All eight following arrivals finished.
  There were 460 calls, zero pressure events, zero pending groups and
  4,492 logical bytes left. A separate interruption test saved while over
  target, then restored without raising the allowance and admitted eight
  distinct bindings before the first job completed.
* In a separate syscall trace of just those eight short arrivals, syncs
  on `current.sqlite-wal` fell from 24 to zero for the short-only control
  and from 226 to zero behind the long job. The failed control included
  retries. These counts exclude saves and shutdown. They measure neither
  all writes nor physical device latency. SQLite can still sync during
  automatic checkpoints.
* A second reader observed every issued lease before dispatch and no
  partial batch on a simulated publication exception. Queue failure
  released all unissued leases. Recovery discarded the newer unsealed
  tail. The training CLI stopped on a full-store suspension and completed
  the same work on explicit repair. Source changes, corrupted hot bytes,
  concurrent workers, different budgets and interrupted ownership retain
  separate tests.

### Execution and comparison costs

Five interleaved runs per configuration on the local CPU with one
foreground process and no competing test or compiler load. The baseline
wheel at `42ff5e5b` has identical application and Rust sources to
`25c1f2ab`. The middle column disables decoded retention on the new
page reader. Values are median elapsed milliseconds with observed ranges.
Each repetition used a new temporary catalog and database. Warm cases
reused their own first pass. Exclude interpreter startup and fixture
construction from these component times.

| Work | Earlier reader | New reader, zero retention in memory | New reader, 8 MiB |
| --- | ---: | ---: | ---: |
| Write 11,500 new answers in pages of 100 | 816 (774–1,012) | 702 (678–833) | 759 (680–820) |
| Read those pages eight times | 404 (390–481) | 376 (308–387) | 292 (233–332) |
| First full comparison, 22,024 positions | 1,848 (1,633–2,276) | 1,771 (1,681–1,884) | 1,925 (1,711–2,007) |
| Replay 250 settled comparison receipts | 601 (562–816) | 269 (250–276) | 306 (281–329) |
| Independently qualify both recipients | 90 (60–98) | 91 (78–106) | 86 (73–90) |

Keep bounded decoded reuse for repeated positions. All 920 repeated
page reads were hits at a charge of 4,886,590 bytes with zero additional
guest calls. The initial comparison median was 4.2% slower than the
earlier reader and the ranges overlap. There is no demonstrated speedup
for first comparisons or qualification. Avoid inferring a whole-run gain
from these component results.

Each comparison used the original addition of zero and its simplified
identity over two sources of 11,012 terms. The 20 visible calls and
22,004 additional comparison calls covered both programs exactly once
per index. All 22,024 comparison positions were inspected. Receipt
reuse still requires the fresh source, pair, policy, complete coverage,
validated seal and recomputed disposition. Reuse avoids opening the pair
twice and taking execution claims for an already completed comparison.
Qualification used no further guest calls and independently returned a
10,883-term prefix for the late mismatch and 11,012 for the exact answer.

### Sustained arrivals and handoffs

Repeat with six 12,061-term sources, one wrong value at zero-based
ordinal 10,883, a 256-position slice and a 64 KiB target. Interrupt the
same rewrite after 10,240 comparison positions, save and restore.
Introduce twelve waves of eight distinct constant bindings, allowing
twelve service turns per wave. Drain, repeat the long proposal under a
fresh cursor, publish and reopen. Compare serial service to the native
pool with three check workers. These checks deliberately force pressure.

| Through the first drain | Serial | Worker pool |
| --- | ---: | ---: |
| Finished short jobs before the first long verdict | 96 | 96 |
| Comparison positions / qualification pairs | 72,366 / 71,189 | 72,366 / 71,189 |
| Guest calls / full recipients | 26,042 / 5 | 26,042 / 5 |
| Group arrivals / completions / pending | 97 / 97 / 0 | 97 / 97 / 0 |
| Storage suspensions / pressure retries | 0 / 0 | 0 / 0 |
| Largest sampled logical page store, bytes | 1,550,195 | 1,543,319 |
| Logical bytes reclaimed | 213,156 | 185,652 |

Calls reconcile as two bindings times 12,061 plus 96 times 20.
In each restored process, one opening group plus 96 admissions less
97 retirements left zero. A repeat took the total to 98 groups without
another guest call or comparison position. The pool issued 387 leases
in 304 nonempty batches and published them in 337 batches. Outer reply
releases consumed 84 ms. Servicing one long owner with process startup
took 8.97 s in the pool and 3.80 s inline. This control checks progress
and recovery. It cannot rank production worker counts.

### What to read in the next system profile

Use the single [workstation repeat](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/quickstart.md#single-workstation-check-before-selection).
Reconcile the opening queue plus `work_added` less `work_removed` with
the closing queue. These process-local counters follow actual inserts
and deletes including replacements, cancellations and maintenance.
Check `replaced_groups` and `original_successors` for fallback fan-out.
Compare claim, intake and reply batch times with their outer release
times. Only profiling enables these totals and the temporary flow
counters. Page counters describe accepted worker slices. They exclude
discarded attempts. Ownership is a count of binding links and can include
finished links awaiting a sweep. Overage alone is not a failure.
Distinguish continued useful completions and reclaim from an aging queue,
pressure retries or an actual full-volume suspension. Preserve quiet or
limited evidence and review it before making a device or adoption decision.

### Local release checks (T266)

The locked release Rust workspace passed 130 tests, including the real
SQLite full-volume error in a private two-page database. Two clean wheel
installations passed the standalone guest, training, replay and audit
check. The first parallel run exposed three shutdown checks which
exercise the historical writer in isolation. That writer owns no
execution store. Only the current evaluator now checks for that
condition. The rebuilt wheel at `b5dc2aab` passed all 1,037 parallel
CPU and study tests. The separate serial group passed 27 tests, AMD
offline compilation passed one and the CPU interpreter passed five.
Those three groups used `5e114698` before the Python-only startup fix.
Triton reported its default floating-point fusion setting. No hardware
kernel run was requested locally. Component timings were collected
separately from compilation and pytest.

The final installed wheel completed a private CPU system rehearsal with
a 2/2/1 split. The profile verified the stopped source, kept the catalog
seal unchanged, advanced generation 1 to 2 and reused verified attempt 1
on a second invocation. The bounded reader rebuilt both this 47,234-byte
archive and the first HIP archive offline. The synthetic 10.06-second
measurement was correctly marked limited. It opened with 94 obligations,
added and retired 260 each and closed at 94. The closing lease count grew
by three, consistent with 574 claims and 571 replies. The reader recovered
487 reply batches, 261 ms in outer reply releases, 274 resident hits, four
page decodes and no storage suspensions. These figures validate the report
mechanics. They do not resolve the workstation decision in T267.

## Second private system capture (T267)

The portable reader verified the first attempt at `077135d5` (archive
SHA-256 `89fa3cf25df1be0ebc1c820ce8eadebc4718d53d27004f2cf41de0b073e7d31c`).
The same pinned catalog and full policy ran at different starting weights,
arrivals and check counts. These are short startup observations.

| Ordinary interval | 25c1f2ab | 077135d5 |
| --- | ---: | ---: |
| Active seconds | 91.82 | 91.13 |
| Recipients checked | 344 | 2,896 |
| Qualification pairs | 26,896 | 73,027 |
| Checks outstanding | 70,388 → 73,908 | 69,040 → 66,144 |
| Storage suspensions at close | 628 | 0 |
| First / improved / alternative | 0 / 0 / 0 | 0 / 0 / 4 |
| Submissions / optimizer steps / examples used | 1,733 / 27 / 861 | 0 / 1 / 32 |

At entry the private archives had 8 and 13 solved entries. Twelve of
the latter were cross-target. Four alternative proofs were offered during
measurement. Their optimizer use cannot be recovered from these totals.
There were no worker losses. The new run issued 41,135 leases and accepted
41,139 replies. Opening 110 groups plus four original successors less six
retirements leaves 108. Oldest age grew from 55,610 to 137,882 scheduler
ticks. All 121 visible deliveries remained queued at the endpoints. There
were 10,839 deferrals. The execution store exceeded the 128 MiB retention
target throughout sampling. Waiting rows can share a leased binding, as
reproduced on CPU. The receipt cannot identify every deferral reason.

Of 2,110,707 guest calls, 2,110,255 were charged to comparisons. Some results
also serve qualification. Of 7,353 completed comparisons, 5,993 were
inconclusive, 1,355 agreed and five improved. Outer claim and reply
transaction releases including checkpoints took 52.30 s combined. Storage
progress recovered. Continued exploration and sustained yield remain open.

### Matched CPU plan (T268)

Compare the captured revision against the candidate on identical synthetic
arrivals and authenticated source fixtures. Exercise long and repeated
windows, a veto, new small jobs, successful updates and restart. Check
identities and full receipts first. Observe time to original credit and
use, work per completion, backlog, releases, drain and repeated executions.
Run timing away from tests. Use local learning receipts as a measure of
consumption only. The primary field outcome remains new verified entries
per active hour and per 1,000 fits with improved and alternative proofs
reported separately. No new device request or default selection here.

### Matched CPU replay (T269–T273)

The admission reproducer queued 100 rows for one leased execution.
The previous count was 100 even though a second worker could claim none.
The new count is zero, then one when the lease is released. During spill or
an ordinary backlog the fresh lane can refill when fast work and dispatchable
fresh fits have run out. The ledger still enforces admission and byte
pressure. A physical storage failure still suspends work. Cancellation,
operator service, FIFO feedback and single ownership continue to apply.

For the matched replay, use the Python tree at `077135d5` and its identical
installed native runtime from `b5dc2aab` (only results and tasks changed)
against the clean `01dc4610` wheel. Run reference, candidate, candidate,
reference in separate processes, each with three new private catalogs and
new archives. Use one PyTorch thread, seed 899, sampling seed 711,
`FittedReplay` with detailed accounting, add-zero only, 256 positions per
slice and 64 KiB of execution retention. Use the real native worker inline
with one simulated dispatch slot and an eight-job batch. Each turn executes
the outstanding jobs in order, commits the batch, processes new arrivals
and consumes FIFO feedback. The candidate can refill in the reply commit.
Use the first available training view for one successful CPU
`Learner.update` with a draw size of eight. Drain, resubmit the first fit
under a fresh cursor, and drain again. Rebuild membership and verify the
ledger. The fitted inputs stay fixed across arms.

The three source IDs A000001–A000003 start at index zero. All return
the index except for a single +1 at index 20 of the last source. The
first has 20 pairs and either just a main entry or an authenticated b-file.
The second has 50 pairs. The last has 257 or 10,001 pairs. Submit
`(program (return (add $index (int 0))))` for the first source at cursors
1 and 100. On turns 3, 5 and 7 add eight distinct constant programs each,
cursors 2 through 25, using a single slot bound to 100 plus the cursor.
The limited first source vetoes the replacement. The short second source
can independently qualify the original. A real wrong answer on the third
source still requires resolving the comparison tail. The authenticated
control requires full comparison before selecting the replacement.

| Case | Arm | Positions compared by first offer | First optimizer use, s | Final drain, s | Nonempty claim + reply releases |
| --- | --- | ---: | --- | --- | ---: |
| Limited, 257 | Reference | 327 | 0.607 / 0.492 | 0.770 / 0.640 | 20 |
| Limited, 257 | Candidate | 327 | 0.456 / 0.863 | 0.630 / 1.235 | 15 |
| Limited, 10,001 | Reference | 10,071 | 1.992 / 1.815 | 2.034 / 1.862 | 94 |
| Limited, 10,001 | Candidate | 768 | 0.225 / 0.350 | 1.874 / 2.603 | 50 |
| Authenticated, 10,001 | Reference | 10,071 | 1.793 / 1.637 | 1.828 / 1.671 | 90 |
| Authenticated, 10,001 | Candidate | 10,071 | 1.733 / 2.279 | 1.765 / 2.321 | 50 |

All twelve runs had identical per-fixture digests for recipient verdicts,
comparison evidence, ordered visible corrections and model parameter bytes
after the update. Each finished 26 programs, checked six recipients and
91 qualification pairs including the repeat, with no remaining work or
pressure retries. Both arms used the same one entry in the limited cases
and two in the authenticated control. No additional credit was awarded for
a limited source. The long fallback gave useful training on turn 4 with
three obligations still open, compared with turn 43 after all work ended.
The 20-pair main-only comparison can now reuse its complete diagnostic
as a veto. This removed 20 repeated positions. Both arms executed 20,242
guest calls in each long case and 754 in the short case. The long fallback
used 71 slices in both arms. The candidate claimed 49 jobs in the reply
transactions. The time in outer releases ranged from 21.3 to 35.9 ms
versus 18.7 to 25.3 ms in the control.

Timers cover first submission through the stated outcome, including
the optimizer. Builds, pytest and other studies ran separately.
`study/replay.py` supplied the exclusive lock, preflight and resource
checks. All observations passed isolation with zero throttling events
and at most 9.82 ms of other accounted CPU per observation. VM timing
still varied. The small controls support earlier use on long vetoes
and fewer transaction boundaries. They leave overall speed, real parallel
service, learning quality and sustained discovery yield unresolved.
Retain exhaustive windows and measure live outcomes before adoption.
The local driver and raw receipts stayed outside the package and Git.
Receipt SHA-256 `72751727f27f652bb9e7e5516ca43f3470e2d6b58bff39e5730d48884c4d72d6`.
The repeatable boundary tests are in `test_evaluation_recovery.py`,
`test_rewrite_failures.py` and `test_verification_receipts.py`.

### Local release checks (T274)

The locked Rust release workspace passed 130 tests. A clean install of
the release wheel at `01dc4610` passed the standalone guest, training,
replay and scoring check. The installed package passed 1,046 parallel
CPU and study tests, 27 serial tests, one AMD offline compilation and
five kernel interpreter tests. Test workers ran outside replay timings.
The monitor, study checks and documentation at `e0d841ee` use the same
package code. No HIP hardware run was made for this phase.

A private CPU system profile used automatic sizing (2/2/1), verified the
stopped source and catalog, and advanced the copy from generation 1 to 2.
Rerunning the command reused verified attempt 1. Offline reconstruction
of the 45,158-byte archive recovered 540 proposals, 127 recipient checks
and 45 optimizer steps in 10.11 active seconds. Of 180 uses, 23 were first
uses. Fourteen of those were among the 30 new alternatives offered in
the interval. The other nine came from earlier offers. No new entry was
solved. Reply transactions included 188 refill claims. There were no
storage suspensions. Pending work grew from 193 to 269 (318 added, 242
removed). This limited run exercised reporting and recovery. It had no
deferred audits and cannot establish steady-state capacity or learning
quality. The matched replays above cover the audit transition.

A second fixture deleted the private database before rebuilding its
portable report. Both new offers reached the optimizer. Four checks left
two net solved entries and zero pending work. Both earlier HIP archives
still rebuilt with their original check and pair counts. First-use
evidence remains unavailable for those captures.

## Third private system capture and endurance (T275)

The requested short HIP system pass on `4bbe9840` used 78.26 s warmup and
91.37 s measurement (2.83 minutes for 2.75 scheduled, excluding setup
and exit). The portable reader verified source, pass 1 and generation
1 → 2. Archive SHA-256
`fce0ea094a6a23677185d92b1dc884929e84e0755b4c7fcb5e38b1472a1dc344`.
The preceding and current windows both imply starting model version
14,722,752 and use the same catalog, reference writer and full matching.
Automatic sizes were 2/12/15 and 2/12/16. The initial work and arrivals
differ, so these are short observations of fresh private histories.

| Active interval | Previous | Current |
| --- | ---: | ---: |
| Submissions / optimizer steps | 0 / 1 | 1,356 / 58 |
| Checked recipients / pairs | 2,896 / 73,027 | 135,025 / 2,287,428 |
| New entries / improvements / alternatives | 0 / 0 / 4 | 26 / 1 / 134 |
| SQLite claim and reply commits, seconds | 52.30 | 11.32 |
| Pending obligations | 110 → 108 | 610 → 1,025 |
| Parked / runnable at close | 19 / 89 | 153 / 872 |

All 18 intervals included submissions and updates. Of 26 new entries,
24 were cross-target and ten verified at least 10,000 terms. All were
model proposals. There were 1,812 fit attempts including retries and 823
fitted arrivals. Of 161 new offers, 79 reached an update in the window,
including 53 of 134 alternatives. Eleven earlier offers also saw their
first use. The remaining 1,766 uses were repeats. Neither long-term yield
nor improvement to the learned model can be inferred here.

The 21,927 replies include 58 completed background audits. Deferring 201
raised the audit count from 77 to 220. Work added less retired was
781 − 366 = 415. Unfinished recipients grew from 321,111 to 459,838.
The owner spent 79.13 s handling results including 66.59 s of thread CPU.
There were 19,520 refills in reply transactions out of 21,944 claims.
Full comparisons reported 874 agreements, five improvements and 11,991
inconclusive results. No semantic disagreement, pressure event or worker
loss was reported. Keep background checks. Further coordinator optimization
and field estimates of steady service remain separate questions.

On CPU, repeated distant visible layouts exhausted fuel. With one active
slot and two parked owners, 15 ordinary batches before save and five
after restart all deferred. Explicit repair at the same fuel stalled
again. An extra tier resolved this particular loop. A separate default
ledger reproduction stopped admitting work at 8,192 parked owners using
only 2,896,677 logical bytes. Neither a claim nor recovering abandoned
leases could make space. The HIP capture never reached this state.

### Active limits and recovery (T275–T278)

Reserve capacity for runnable owners, including work with a lease. Charge
each owner for its manifests, pages, gaps and pins even when another owner
shares a pin. Keep a separate total of distinct durable bytes. Parked
obligations retain all inputs and partial evidence on disk. A paused
maintenance job must reacquire both worker and byte capacity on resume.
The first resume check exposed a bug here. The new count and byte
regressions fail if a paused job can displace training work.

An explicit repair pass records a cutoff, a cursor and a fuel allowance
in the same database as the obligations. Admit one more repair per claim
while space permits. A new failure falls beyond that pass. The same
request survives restart. New fuel is opt-in. In saturation, wait for
retirements to offset the last batch or give active work a round of
service before replenishing the fresh lane. Preserve single ownership
of each execution, FIFO ordering of competing checks and reserved turns
for independent audits and maintenance.

The monitor and portable windows distinguish queue events from finished
programs. The change in pending work equals admissions minus retirements.
The change in parked work equals new suspensions minus reactivations and
canceled suspensions. Track runnable,
blocked and repair counts together with active charges, durable bytes,
age, first uses and completed checks. See the
[operator contract](contracts/operations.md). A growing parked count can
consume disk even when runnable work is stable. Repair the cause or
authorize more fuel before explicitly retrying. Real storage exhaustion
still stops intake.

### CPU endurance and recovery (T279)

Use [the pre-cutover driver](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/endurance.py)
with the matching test fixtures and each build's native extension. Put
`tests` on the import path. The driver submits 8,193 distinct proposals
of one loop that counts to the index. The fixtures match at 0–23 and
50,000–50,003. The latter layout exhausts the standard fuel. This stresses
many owners sharing one computation. It does not model the distribution
of live proposals. Every 1,024 arrivals also submit an ordinary constant.
Keep the default 4,096 active slots and reduce the active byte budget
to 128 KiB for this case.

After all eight constants finished, 8,193 parked owners retained
15,644,257 distinct logical bytes and used zero active seats or bytes.
Checkpoint a fresh identity rewrite with a lease outstanding. Reopen,
finish that proposal and check that only the first entry is trainable.
Authorize one extra tier. Save again after 4,096 service steps and
complete the repair pass after reopening without a new request.

The pre-cutover run at `245386b0` and the installed wheel at `f47a366f`
produced identical counters at every observation and identical final
digests. Both runs admitted and retired 8,202 owners. Exactly 8,193 parked
and all 8,193 resumed. There were 16,388 recipient checks,
16,384 reuses and two offers. No active charge, pinned object,
pending delivery or unfinished work remained. Both databases passed
`integrity_check`. The two counter logs had the same SHA-256 digest,
`b7c5d886acdda6143f92b4237f32ec96e41f4c67513dc5745a9293706d40bf56`.
Each run used a private save and counters. Builds and other checks
shared the VM, so these runs establish correctness only.

| Receipt | Value |
|---|---|
| feedback | `81a49d88d4c1bf7948edf48fa09a612c10c1e3217b7ae15fef1b5c9d03b53c43` |
| generation | `2` |
| evidence | `d275f2fe16ce6c7a843953d5294be21f366ad77c2c457e215b6dd1ea49735a5b` |
| membership | `6880b77be86c98dd96caf303a259cb063e7729d49065bd363cf244eb07a06238` |
| learning | `b609c4a669692608ff231fef4fa7a7e79063fdb7b1c2266f19c122dd444666a3` |

For a separate default-budget check, submit 129 single-span owners to
`WorkLedger`. Owner i pins its 4-byte little-endian ordinal repeated
2²⁰ times. Claim each and suspend it using the pause transition.
This retained 541,114,680 distinct logical bytes, more than twice the
256 MiB active allowance. A fresh owner sharing the first pin survived
closing the database mid-lease. Recover just that lease. Request repair
and fill until the normal watermark. At 48 active owners (201,344,946
charged bytes), 81 were still waiting. Reopen and finish each job in
order, verifying every returned byte. All 130 owners retired, including
the 129 repairs. All pins were released and SQLite integrity passed.
This exercises real byte accounting and opaque pins separately from
the fuel workload. Logical bytes exclude database and checkpoint overhead.

## Selection and trade-offs

The maintainer chose universal coverage, complete b-files, background
work after an irreversible rewrite veto, opt-in review and guarded
simplification. Throughput is one cost of those choices. The evidence
below supports one implementation of them. It cannot establish a
long-run improvement in learned quality. Keep the existing proposal,
donor, assignment and solver defaults. The [cutover inventory](retirement.md)
identifies the alternative builds, retained regression cases, exceptions
for stored identities and rollback. This decision concerns the code.
It does not activate a new workstation archive.

| Criterion | Evidence and disposition |
|---|---|
| SC-001 · Exact coverage | The [range panel](comparisons.md) checked all 128 queries. The guest replay matched the independent lists on 64 archived bindings, with the same digest for isolated and concurrent readers. Keep signed ranges, shared execution and independent recipient evidence. Never substitute an arithmetic exclusion, a missed layout or a prefix-only verdict. |
| SC-002 · Shared evaluation | A thousand eligible recipients used 24 calls on 24 positions. Reopening with cached verdicts used only the 12 origin calls. The long controls shared 1,578,727 calls across 2,078,729 comparisons. Count speculation, escalated budgets and reissued interrupted work separately. Preserve exact stamps and collision checks even where bypassing them might be cheaper. |
| SC-003 · Honest extent | All five witnesses failed at 11,362 after 11,361 matches and earned zero weight. The valid expensive control reached 10,003 positions including index 245,060. Keep independent visible correction, source authentication and the full-end gate. Neither a sampled tail nor an exhausted prefix settles a source. See [the original-source results](#correctness-and-scale). |
| SC-004 · Historical review | [Migration and maintenance](#stopped-state-migration-and-maintenance) cover missing sources, changed splits, provenance, duplicate and alternative supports, paused jobs and cancellation. An unchanged repeat gave no new credit or calls. Keep follow mode opt-in. Backfill takes worker capacity and can withdraw unsupported examples. |
| SC-005 · Rewrite safety | Keep the [reviewed v6 selection](rewrites.md#follow-up-decision-before-convergence) under the live guard. Of 66 complete incremental reserve windows, 63 agreed and three exhausted together. No changed integer, changed trap or lost value was seen. The many missing original files preclude a blanket equivalence claim. Retain the original on inconclusive evidence, report fuel effects separately and withdraw dependent claims on disagreement. |
| SC-006 · Related programs | Keep deterministic structure and model inspection. The [chronological controls](related-evidence.md) distinguish absent families from rank misses. Shape rediscovered three then two entries versus two then two for the incumbent. The extra result was family-specific. The live shortlist lost a useful donor. Keep the incumbent for edits. |
| SC-007 · Proposal yield | [The allocation and fitter panels](policy-evidence.md) found 95 general calls in each incoming arm, identical eligible sets and some different assignments. The proposed redirection benefited from seeded parents in 17 of 21 extra first admissions. Mature timing failed isolation. Preserve the fast fitter, Z3, independent draws, existing stateful share and optional donor behavior. No alternative demonstrated a sustained yield advantage on held-back families. |
| SC-008 · Sustainable service | Keep one durable scheduler. [Arrival controls](#paced-arrivals-t240) cost more than a non-durable independent loop. [Matched replay](#matched-cpu-replay-t269t273) restored first use on turn 4 versus 43 with identical eventual receipts and model bytes on the long veto. In the third HIP window runnable work still grew. The endurance checks remove a deterministic stall. They cannot establish a sustainable arrival rate. Track pressure, completed work, credit uptake and disk growth in ordinary monitoring. |
| SC-009 · Recovery | Keep format-6 preview and one-way import, then use only paired checkpoints. Retain the stopped source for historical replay. Test model, optimizer, data position, RNG, unfinished work and eligibility on both sides of restart. The reader cannot infer total migration cost for the workstation. No automatic conversion or in-place downgrade. |
| SC-010 · Evidence | The [replay controls](#paired-arrivals-and-scheduling-controls) and profile fault tests preserve zero discoveries, overruns, missing optional data, interruptions and verified partner observations. A changed source cannot join a previous run. Disagreement excludes the affected candidate. Preserve resumable profiling and the historical driver revisions. |

The three already completed HIP system windows supplied 91.82, 91.13
and 91.37 measured seconds. They identified execution storage pressure,
admission starvation and remaining backlog respectively. All were useful
despite the limited intervals. No device time was requested for this
cutover. The third window predates the parked-work fix. There is no
post-cutover device rate. Check the existing monitor during normal use
before considering any additional device experiment.

## Final CPU validation (T155–T159, T280)

### Recovery and cleanup verification

The locked workspace passed all 124 Rust tests in both the test and
release profiles. Rustfmt checked the 42 changed Rust files. Cargo
metadata and feature checks used the lockfile. The existing `rustix`
dependency supplies file and mapping features. No new service or Python
runtime dependency is needed. Build the wheel as in the
[CPU workflow](../../.github/workflows/cpu.yml). The final release check
used a separate target directory and a fresh virtual environment, with
the previously installed Python dependencies available to that environment.
The standalone test ran outside the repository with `python -I`, no
library path override and the revision pinned to `1c382c9e`. License
files, native exports, solver loading, guest execution, fresh training,
restart, scoring and replay passed.

The endurance and matched replay comparison used the installed `f47a366f`
wheel. The native build ID and the installed Python modules were checked
against Git. A preliminary source-tree run with an ambiguous import path
was excluded. On all three fixtures, the retained scheduler reproduced
the historical candidate's turn of first use, comparison counts, slices,
guest calls and transaction counts. All twelve [previous observations](#matched-cpu-replay-t269t273)
agreed on verdicts, evidence, ordered corrections, optimizer inputs and
weight digests. Omitting refill on the retained evaluator still reused
the main-only diagnostic and deferred the tail. The historical reference
requires its own revision. These checks cover observable outputs with a
fixed seed and inputs. They do not establish identical timing.

The [rollback fixture](#stopped-state-migration-and-maintenance) matched
its original file manifest and producer revision. Restoring a copy with
`d3454acb` reproduced the same generation, model version, optimizer,
pending draw, pending fit and training signature. Historical replay
correctly reported the intentional constant-zero mismatch after one term
alongside four passing bindings. The historical command exits nonzero
for that negative control. On the new wheel, preview and activation
agreed on the migration digest. All four retained bindings replayed,
generation 1 scored successfully, two combined rankings matched exactly
and a structural query by program succeeded. A separate finite review
processed five items in ten slices and 144 guest calls. Repeating it
processed zero items. The original save and catalog remained unchanged.

### Failures examined during validation

* When the last usable checkpoint failed a template commitment check,
  fallback reported an empty rejection list. Preserve the actual causes
  through older checkpoints, including a final failure.
* The detailed profile retained the latency distributions but no longer
  printed them after removal of the matcher setting. Render worker
  latency from the handoff diagnostics. Rebuilding the affected archive
  recovered the evaluation service row with 217 observations.
* The solver cutoff test now uses the real evaluation stream, including
  a warm-up fit whose recipient proofs arrive after measurement starts.
  Correct the test imports, worker timestamp, canonical recurrence and
  proposal receipts to use the retained interfaces.
* Refit provenance includes a run-specific proposal identity. Hold that
  identity fixed for the hidden-term comparison. The only difference in
  the original two parent records was that ID. Keep the assertions on
  the complete parent and next edit.
* A failed execution at index 1,000,001 previously counted as a miss in
  an old test. The deferred value is actually correct for the unmodified
  source. Check the gap before repair, then verify a perfect or a partial
  parent after repair against both the correct and a changed term.
* The blocked transport and worker replacement checks exceeded their
  test deadlines under shared load. They passed alone with unchanged
  deadlines. Run those four cases in the serial group. Operational time
  limits and worker defaults are unchanged.

### Operator checks

A separate CPU system pass ran on a private copy of the migrated
fixture with one fast, one solver and one check worker. It verified
the stopped inputs and advanced only the copy from generation 1 to 2.
The requested eight seconds produced a 10.04-second complete interval.
The second invocation reused attempt 1. Offline reconstruction of the
35,489-byte review reproduced 151 checks, 27 offers and 388 example
uses. Admissions less retirements were 594 − 485 = 109, consistent with
pending work growing from 148 to 257. No item parked. This short
collection checks the profiler and conservation equations. It cannot
estimate steady-state capacity. All three earlier HIP reviews still
rebuilt with 344, 2,896 and 135,025 checks. Phase 17 used zero HIP minutes.

Three 60-second CPU training intervals used the installed release on
separate copies of the same migrated generation 1 (model version 2).
The automatic run settled at 2 fast, 2 solver and 1 check worker.
The fixed run used one of each with full comparison on misses. A new
process resumed it for the second interval. Maintenance was off. All
three progress streams went through the monitor. In all 39 reports,
admissions less retirements matched pending work, runnable and blocked
counts summed to pending, and parking deltas reconciled.

| Copy and action | Generation | Model version | Total added | Total retired | Pending |
|---|---:|---:|---:|---:|---:|
| Automatic | 2 | 1,424 | 2,721 | 2,206 | 515 |
| Automatic drain | 3 | 1,424 | 2,723 | 2,723 | 0 |
| Fixed | 2 | 1,485 | 2,846 | 2,303 | 543 |
| Fixed after restart | 3 | 2,612 | 5,175 | 4,297 | 878 |
| Fixed drain | 4 | 2,612 | 5,179 | 5,179 | 0 |

Pending fits can still become verification obligations during a drain.
Both drains finished with all three worker stages empty, no parked work
and zero worker failures. The frozen source still matched its manifest.
The two configurations exercise different settings on a tiny repeated
catalog. Do not rank their speeds. Even here, incoming work outpaced
retirement during training. Check the trend in runnable and parked work,
storage use, drain time, verified discoveries and optimizer use together
on ordinary runs. The hardware-specific steady-state rate remains unknown.

### Final test matrix

The clean installed-wheel rerun at `1c382c9e` passed all 842 tests
available without hardware. The groups ran sequentially. Numerical
libraries used one thread. The serial group did not overlap a build,
endurance run, benchmark or another test group.

| Group | Passed | Elapsed |
|---|---:|---:|
| CPU, four pytest workers with work stealing | 805 | 259.90 s |
| Serial, distribution disabled | 31 | 151.87 s |
| AMD compilation, interpreter disabled | 1 | 3.94 s |
| Triton interpreter, separate processes | 5 | 70.81 s |

Triton reported its default floating-point fusion setting. Neither of
the two hardware-only tests was run. The profiling change was also
verified by rebuilding the affected portable report. The
[retirement inventory](retirement.md) identifies the retained interfaces,
earlier drivers and reasons for preserving stored identities.
