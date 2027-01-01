# Automatic checkpoints and training progress

## Decision

The [three automatic trials](checkpoint-verification.md) now include the
workstation comparison proposed here and the Phase 34 follow-up.

The private HIP retry at `5c8f0265` recovered the exact exit checkpoint
and learned again. It also exposed expensive captures and a slow first
rotation. Use it as the baseline for the following CPU changes. It ran
**before** these changes. Keep the format-6 original and installed
generation 1 stopped. Preserve the protected checkout and rollback assets.
The [remaining decisions](convergence-recovery.md#performance-decisions-and-dependencies)
still require independent evidence.

## What the workstation established

T503 and T522 used the original reader on the supplied
`checkpoint-production/v2` report. Its SHA-256 was
`f13be3a2ef8fac2344bb13136a157f6ecfd2733a7b24ea794530bee1d14d5c52`.
Its bytes matched the final log line. Keep the raw diagnostics outside Git.
The host matched the installation, candidate sources and approved full
audit before validating the initial cut, three periodic cuts, exit and
fresh learner. Each cut covered the original 29,970,545 events in
234,725 blocks and 29,341 shards. The first save copied 7,008,198,940
bytes of immutable history. Later saves reused them without repairs.

The wall time was 4,982 s excluding build. The first open took 464 s.
At the measured cuts the automatic allocation had settled at 2 fast,
12 solver and 16 check workers, with 64 proposals and 32 examples per
batch. One prompt matched a pinned short-entry exclusion before generation
3. The previous [catalog failure](checkpoint-costs.md#diagnosing-a-stopped-trial)
did not recur. The uninstrumented `47b5ddf7` failure remains unattributed.

All times below are seconds. Training continued during background work.
Capture and settlement occupied 673.65 s in total. The three waits for
the verifier at settlement were each under 0.04 ms.

| Generation | Capture | Live evidence expansion | Backup | Concurrent verification | Settlement | Learner probe within settlement |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 254.29 | 79.45 | 53.04 | 290.45 | 20.44 | 20.15 |
| 3 | 170.19 | 70.23 | 53.23 | 1,813.23 | 23.53 | 21.52 |
| 4 | 180.72 | 84.77 | 40.86 | 430.96 | 24.48 | 23.02 |

Exit drained in 0.52 s and made one synchronous publication in 561.13 s.
There was no late or folded worker receipt, solver timeout, new worker
loss or outstanding retirement debt. The fresh process restored generation
5 in 354.89 s, checked the prefix again and advanced the model from
14,723,149 to 14,723,150 with changed weights. The earlier 397 updates
on 12,704 examples included 315 during verification. Crossing batches
accounted for 34, 5 and 3 evaluation completions and zero updates.
No settlement contributed learner work. The prior [fixed series](checkpoint-overlap.md)
made 125 of 143 updates concurrently and paused for 938 s over five saves.
The loads and cuts differ. A rate comparison would be misleading.

The observed free-space low was 566.53 GiB, 123.75 GiB below the
initial reading and above the 144.23 GiB reserve. This is a sampled
filesystem delta. The private trial omitted the installed rollback
tree and cannot establish T426 device peaks or a 24-hour growth rate.

## Evaluation intake

T523 separates polling, completed checks, released pages and updates.
The three windows below count only complete batches before verification
finished. Depth and ready counts were sampled at the end of each window.

| Verifying | Poll batches | Evaluation completions | Released pages | Updates | Updates/s | Ready executions | Evaluation depth |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 27,239 | 55,172 | 114 | 91 | 0.314 | 93 | 85 |
| 3 | 133,901 | 212,256 | 239 | 177 | 0.098 | 217 | 67 |
| 4 | 31,578 | 51,693 | 37 | 47 | 0.109 | 314 | 65 |

Two changes account for the drop in updates per second. Evaluation
completions per second fell from 190 to 117 and 120. Updates per
1,000 completions also fell from 1.65 to 0.83 and 0.91. Page releases
fell from 0.393 to 0.132 and 0.086 per second. Each update still used
32 examples. These ratios describe a mix of work. Completions can
represent repeated slices of the same program, and feedback may come
from an earlier window. They cannot establish that fewer programs qualify.

At the three samples, fast and solver depths were zero. The process group
averaged about 15 CPU cores in use. The last 15 seconds of training
before the generation 4 capture had only one page and one update even
with the previous verifier finished. That window is too short for a
matched control. It reinforces the need to record why intake stalls.

The Rust scheduler counts distinct execution keys available to training.
It excludes maintenance, parked work and siblings of leased jobs. At
each sample, ready work plus fast and evaluation depth exceeded 96.
That condition alone does not close intake. Under backlog, the scheduler
allows a fresh page once fitting, fresh work and any required service
round have cleared. In the disposable five-binding test, four additional
slices released the hold while all five bindings remained pending. Adding
another fresh request reinstated the hold. Learning draws also depend on
which work produces feedback. The slower final window persisted even
after verification time fell, so the long rotation alone cannot explain it.

Keep admission, fairness, credit and worker sizing unchanged. A timed run
now counts the first reason for a deferred poll and its duration. The
reasons are storage, draining, fitting, fresh work, service turns and
ready fits. These polls can handle completions, so their duration includes
useful work. The one-second depth sample reuses the ready count.
The trial separates each window from the crossing batch and accepts
older reports without these counters. Future analysis should compare
hold shares, released pages and updates per second before changing policy.

## First rotation

T524 compared the first conversion of a recovery image with reuse of
unchanged frames. Integrity, reference checks and packing below are
separate wall intervals. CPU is the verifier thread over the whole
background interval. Device traffic covers the whole cgroup during
the concurrent training window.

| Generation | Integrity s | Foreign keys s | Pack s | Pack verification s | Verifier CPU s | Cgroup read/write GiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 135.15 | 50.12 | — | — | 273.29 | 11.9 / 21.3 |
| 3 | 419.92 | 752.31 | 228.29 | 67.07 | 603.42 | 84.7 / 73.0 |
| 4 | 132.52 | 50.94 | 68.21 | 68.28 | 394.93 | 20.3 / 16.7 |

Generation 3 packed all 16,353,689,600 bytes from generation 1, writing
9,888 MiB plus 18.1 MiB of index. Generation 4 wrote 1,207 MiB plus
18.4 MiB. Most of the extra time preceded compression. The verifier
spent about 1,210 s off CPU in generation 3. Device traffic and I/O
pressure rose, but scheduling, competing readers and cold pages remain
possible contributors. No per-query physical read counter existed.
Timed saves now record thread CPU and Linux input/output block counts
for ledger verification, references and pack construction. The ledger
includes the integrity check. Pack counters include work nested within
the pack span. Never sum nested timings or attribute all cgroup reads
to the verifier.

A 79,519,744-byte SQLite fixture used 160,000 text parent keys and
480,000 out-of-order foreign keys. The exploratory screen rotated the
order three times. Each run reopened the native immutable reader, asked
the OS to discard cached file pages, checked integrity and ran two full
foreign key checks. Linux charged
155,280 input blocks to each integrity scan and zero to each subsequent
reference scan. Median wall seconds follow.

| Cache target | Integrity | First reference check | Repeated reference check |
| --- | ---: | ---: | ---: |
| 2 MiB | 7.89 | 1.97 | 1.73 |
| 16 MiB | 8.04 | 1.74 | 1.74 |
| 64 MiB | 10.02 | 1.34 | 1.26 |

The larger cache helped the random probes and added overhead on the
sequential pass. To check the selected change without competing tests,
we ran four more alternating pairs. Both arms start with SQLite’s 2,000 KiB
default. One switches to 64 MiB only after integrity. The median first
reference check fell from 1.807 to 1.220 s and the repeat from 1.795 to
0.990 s. The integrity medians were 7.170 and 7.138 s. This isolates a
warm-page benefit. The per-connection suggestion applies only to the
private publishing reader, leaving the live writer and workers unchanged.

## Recovery frames

T525 applied the production pack, seal check and reconstruction code
to fresh private directories. Only this experiment varied the in-process
width. Three rotating orders used the same 64 MiB input of
4 KiB blocks, each containing 1,950 pseudorandom bytes and repeated
padding. Change one page in each of 175 sampled eight-page groups,
replace 20 sampled sixteen-page groups and append 230 pages and a
partial tail. Seed 202610 fixes overlaps. Read every restored byte,
then damage each new index and pack independently. All 18 complete
images matched. Both the sealed check and reconstruction rejected the
damaged files.

| KiB | Initial pack + index MiB | Delta pack + index MiB | Delta index KiB | Initial archive s | Delta archive s | Sealed delta check s | Restore delta s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 31.87 | 2.31 | 616.6 | 1.89 | 0.82 | 0.046 | 0.624 |
| 16 | 31.31 | 2.65 | 308.3 | 1.61 | 0.79 | 0.048 | 0.594 |
| 64 | 30.98 | 6.03 | 77.1 | 1.90 | 0.92 | 0.047 | 0.477 |

Times are medians. Archive includes verification before retirement.
Restoration reconstructs into memory, checks the compressed frames and
the full ordered image. Byte counts exclude small manifests and
filesystem rounding. Close times are inconclusive. The final workstation
sample of 4,096 strata projects 501, 594 and 1,307 MiB respectively for
the generation 4 to 5 change, including exact index sizes. The exit
rotation archived generation 3, a different comparison. Neither one
sample nor the [earlier locality experiment](checkpoint-costs.md#sqlite-page-locality)
establishes the future change distribution. Keep 64 KiB and its existing
reader. Reconsider a versioned 16 KiB layout if multiple real deltas
show persistent savings after including cold restore and index checks.

## Selector receipts

T512 and T526 found 1,774,306 cold misses, followed by 587, 1,174 and
467 misses. Each changed cut reused the entire prior count. At exit
1,776,534 keys occupied 96.8% of the previous 1,835,008 limit. There
was no overflow yet. A fixed exhaustion date would assume stationary
work and no restart.

A checkpoint session now keeps 32 independently growing sets selected
by the low five bits of the first receipt byte. The full 32-byte key still
covers the complete reconstructed proposal, selectors and ID. Each
part holds at most 114,688 keys. At most 3,670,016 keys use 112 MiB
of payload plus table slack and transient allocation. Growth near
the old limit doubles one table at a time. A full part continues
checking every unfamiliar proposal. Rejection never earns a receipt.
Only successful comparisons may be reused between writer and frozen
scans. A scan temporarily borrows the set under a mutex. No SQLite
connection, callbacks or expanded proposals cross threads.

A standalone Rust check used the same container methods and evenly
distributed synthetic keys. Process RSS was 67.9 MiB at 1,776,534
and 1,835,008 keys and 133.9 MiB at 1,900,000 and 3,670,016.
It rechecked every insertion, including 1,024 over capacity. Only the
first 3,670,016 were present. This illustrates a real cost of growth.
Even though only one part resizes per insertion, most will grow over
a short interval near the old limit. Actual occupancy varies with
hash distribution. A separate skew test saturated a single part
and verified that another part could still learn a receipt.

## Frozen publication and settlement

The 60–120 s pause objective triggered T515. Subtracting the old
expansion spans from capture leaves 175, 100 and 96 s. This estimate holds
other work constant. The first replica, SQLite backup, hashing and
live scans still cost time. Deferred CPU and I/O can compete
with training. The new implementation keeps a single pending save.

1. At capture, the coordinator reads the four ordered compact input
   digests, the actual membership, learning root and generation. It
   freezes the learner, work backup, configuration and clock under
   the same native ticket. A changed input set takes the place of
   the expanded evidence digest **only in the private authorization**.
   A public reader rejects this form. Reusable roots, unsupported
   schemas, first saves and synchronous saves retain the direct path.
2. A separate reader rechecks the image and compact inputs. It expands
   changed joins, checks membership against rebuilt winners and verifies
   the other roots, ledger, imported history, transition and steps.
   The reconstructed authorization must match every frozen byte.
   A locally valid copy with changed rows is insufficient.
3. The coordinator checks the original writer, parent, private file,
   dependencies and verified inputs. Only the derived evidence field
   and its metadata checksum can change. The coordinator syncs and
   rechecks the resolved marker, including the authorization's identity,
   before the existing single rename. Failure stops progress and retains
   the prior recoverable pair. There is no new public format or second
   recovery path.

The verifier opens and authenticates the sealed catalog mapping once.
It passes that immutable projection to the owner. All original files stay
in the dependency check. Visible parent scores and best counts need the
number of terms, which the native layout already supplies. Fetch it
without serializing every large integer and decoding its JSON again.
Unknown entries still fail. Buffered jobs and fits still check the
actual prompts. The coordinator retains PyTorch restore, RNG, compact
weight checks and export. Synchronous exit retains the complete checks
and uses the same length lookup, single catalog mapping and private
reader cache.

The previous audit remains applicable to the immutable imported prefix.
The changed package and native tree affect admission accounting,
checkpoint receipts, verification scheduling and lookup of visible
widths. They do not change occurrence decoding, prefix order, audit
semantics or the initial installation. The new receipt binds those
inputs and retains the original audit identity. Preserve the earlier
candidate and its receipt for historical reproduction.

## CPU comparisons

All timings use disposable inputs and the installed optimized wheel.
The comparisons below ran separately from the test suites. They do
not evaluate the HIP performance criteria.

### Changed evidence

Use one compact 4,096-proposal database with distinct evaluations. On
each of eight cuts append one JSON whitespace byte to a different binding.
The changed byte invalidates both the binding and proposal leaves.
Read the reference without a cache, back up once, and compare two
independent warm caches in alternating order. Both paths use the same
fresh immutable reader for verification. Exclude the common backup,
reference read, serialization and training. Medians in milliseconds follow.

| Path | Coordinator root work | Through verified roots | Process CPU |
| --- | ---: | ---: | ---: |
| Expand on writer | 366.2 | 666.4 | 666.3 |
| Expand on frozen image | 78.8 | 686.2 | 685.9 |

Median coordinator time for this component fell 78.5%. The coordinator
finished sooner in all eight pairs. The frozen path finished the full check first in
three pairs. The 3% median total difference is inconclusive. The change
moves work and does not remove the independent proof. Both paths matched
the uncached public roots on all nine cuts, including the cold cut.
Each warm scan reused 4,095 selector receipts and rechecked the changed
one. Independent tests changed the backed-up rows before hashing, the
private authorization and the resolved marker. All three were refused.
An intervening live update was absent from the verified cut.

### Retained prompts and shutdown

On 5,000 entries with 16 visible terms each, eight alternating passes
returned the same lengths. Median lookup took 70.75 ms with full JSON
and 0.80 ms from the authenticated layout. This isolates only the length
requests. Parent validation, database restoration and model creation
still have real costs.

Run the existing scheduling control in a wheel with test fixtures available.

```bash
PYTHONPATH=tests:. python scripts/checkpoint_scale.py --events 256 \
  --shape distinct --saves 4 --overlap-updates 2 --repeat 3
```

Each arm imported 256 distinct events, made four requested saves and a
synchronous exit, then reopened generation 6 at nine updates. The three
alternating pairs matched learning, optimizer, RNG and continuation.
The trial deliberately waits after two updates. Median milliseconds
are independent across 12 cuts and three whole runs per mode.

| Schedule | Capture | Settlement | Total pause per cut | Through shutdown | Shutdown alone | Restore |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Synchronous | 331 | — | 331 | 1,871 | 340 | 320 |
| Periodic | 104 | 174 | 276 | 1,791 | 349 | 322 |

Periodic finished first twice. Its median process CPU was 2.016 s
against 1.855 s. No claim of sustained speedup follows from these
small windows. Compare useful releases and updates, including all
waits, against the same workload on the workstation.

### Direct comparison with the previous build

For each pair, run `scripts.checkpoint_scale.trial` once per installed
wheel in a new process using a private in-memory filesystem. Use the
same driver for both, 256 distinct events, four periodic cuts and
one deterministic fast miss per cut. Alternate which build runs first.
The timed window starts after one initial update. It includes four
captures, the requested updates, verification, settlement and exit.
Restoration is separate. Each pair must reproduce the same populations,
learner, optimizer, model version, draws, random states and next step
after reopening generation 6.

The first four two-update pairs gave median windows of 1.754 and
1.961 s. We repeated four pairs with the starting order reversed.
Over all eight pairs the previous build ranged from 1.637 to 2.548 s
and the new build from 1.707 to 2.856 s. The new build finished first
three times. Its median paired difference was +4.3%. The median per-run
wait increased in **all eight pairs**. There is little time to hide a
background check when settlement is forced after two updates.

We also tested twelve updates per cut to separate this effect from
the cost of useful work. Times below are independent medians in ms.
Capture, wait, settlement and pause are per cut. Wait is already part
of settlement. Pause includes capture and settlement. The remaining
columns are per run, including shutdown in both window and process CPU.

| Updates per cut | Build | Capture | Wait | Settlement | Pause | Window | CPU | Shutdown | Restore |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | `5c8f0265` | 130.5 | 18.6 | 160.0 | 286.7 | 1,856 | 2,043 | 344 | 328 |
| 2 | `36c4b7ab` | 117.5 | 32.2 | 175.1 | 286.4 | 2,005 | 2,316 | 351 | 328 |
| 12 | `5c8f0265` | 139.1 | 0.05 | 123.5 | 251.3 | 2,830 | 3,098 | 337 | 368 |
| 12 | `36c4b7ab` | 104.3 | 0.05 | 118.0 | 221.7 | 2,700 | 3,040 | 333 | 320 |

With twelve updates, all four pairs had lower median capture and
lower median pause on the candidate. The first two pairs took longer
through shutdown and the other two finished sooner. Median paired
window change was +0.8%. Paired changes compare each run with its
own control before taking the median. They can differ in sign from
the ratio of the column medians. Shutdown alone showed no clear gain
at either spacing. On this shared host the spread is too large to
claim a throughput or shutdown improvement.

All twelve pairs matched on the recovery checks above, with four fast
and four evaluation completions per run. The first series reopened
at nine updates and the second at 49. The results support testing
shorter coordinator pauses on a private workstation copy. The two-update
case is a warning that earlier settlement can consume the time saved at
capture. Preserve that result and measure useful work and competition
with the verifier before any adoption decision.

## Validation and limits

The locked release wheel at `36c4b7ab` supplied the application and
native code. All 65 Python files matched the checkout. The changed Rust
files passed formatting checks and the shell scripts passed syntax checks.
The final changes outside the wheel cover controller receipt compatibility,
test doubles, documentation and reviewed pins.

- The locked Rust workspace passed 136 tests. The separate PyO3 library
  run passed 29 including overlapping coverage.
- All 2,026 non-HIP Python tests passed across the isolated transport,
  parallel, serial, offline Triton compilation and interpreter suites.
  The serial run included the 8,193-owner endurance case. Three root
  fault injections initially failed at the test double's old signature.
  After forwarding the capture options to the real calculation, all
  six root and learner corruption cases passed. Two hardware tests
  remain outside this CPU run.
- A wheel from `5c8f0265` installed a five-event format-6 conversion.
  The new wheel refused a foreign apply, checked ordered bytes, trained,
  reopened generation 2, and recovered independently with each of the
  two copies unavailable in turn. Generation 1 scoring, four replays
  and all three offline inventories were unchanged.
- A Docker adapter ran the automatic three-save controller on a private
  640-event installation with the candidate wheel. None of its six updates
  on 185 examples fit entirely inside a short verification interval. A second
  rehearsal inserted a nine-second delay before each background check
  in the test process. It counted 37 of 43 updates during verification.
  Both made one exit write, reopened generation 5 in a fresh process,
  completed another update and left the source inventory intact. The
  delay exercises ordering only. This did not exercise Podman timeouts.
- The old and current readers accepted the original workstation evidence.
  The new reader accepts an earlier exit record without thread scan
  counters and rejects a partial group. The original full audit and
  installation identities remain unchanged.

The [second private comparison](checkpoint-verification.md) used the same
installed input and automatic settings for all three checks, first and
later rotation, total capture and settlement, exit and restart.
Defer evaluation intake and throughput work to Spec 011. T022 and T274 still
need representative rate evidence. T082, T276 and T426 still need
device peaks, 24-hour growth, fallback, relocation and rollback at scale.
Keep [branch reconciliation](convergence-recovery.md#branch-reconciliation)
and training cutover separate. There is no need for another migration.
