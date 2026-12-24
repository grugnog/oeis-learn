# Local implementation evidence

## Baseline and inputs

The reference is f722d1cf. Its src, crates and tests are identical to the
locked d3454acb build used for the six [baseline groups](quickstart.md#setup-and-baseline).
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

No device time requested or consumed. Pending evidence does not authorize
a live policy change.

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
streaming, escalating budgets and production cutover remain in US2.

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

The [archived replay](study/fitted.py) executes the 64 non-loop controls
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
