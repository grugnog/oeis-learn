# Live storage and checkpoint experiment

> **After the exchange.** The current tree supports SQLite working state
> with sharded Parquet history. See [current commands](quickstart.md#current-command-map)
> and [results and outstanding evidence](results.md#post-exchange-cleanup).
> Historical commands and comparisons below belong to their recorded builds.

## Final implementation

The standard publisher records terminal evidence, full delivery identity
and ordinary learning step boundaries. Temporary binary/reduced receipts,
trial schema writers and shared-step layouts were removed. Borrowed reads
and contiguous tensor hashing were already shared. No isolated gain for
either is claimed. Historical controls remain at `0b0fdab7`. The retained
delivery and learning tests use the selected implementation.

## Run the comparison

On the workstation, run the [Podman launcher](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/scripts/pilot-storage.sh)
from the checkout root. It checks the image revision, mounts no training
state and writes into a new private directory under the home directory.

```bash
bash scripts/pilot-storage.sh --live
```

In a CPU environment with the matching wheel already installed, the
equivalent command takes a new output directory.

```bash
python -m scripts.profile_storage "$HOME/oeis-live-$(date +%s)" \
  --live-trial --repeat 2 --copies 2 --updates 4
```

Each round starts five separate processes in the following order. Even
rounds reverse the order. The driver keeps one temporary state at a time.

| Variant | Proposal keys and digests | Learning boundary | Range writers |
| --- | --- | --- | --- |
| original | Text | Per step | 1 |
| receipts | Binary | Per step | 1 |
| steps | Text | Shared | 1 |
| combined | Binary | Shared | 1 |
| combined-parallel | Binary | Shared | 2 |

Each process admits five waves of 16 fits. Each fit has one to four
independent producing cursors. Each wave drains pending work, runs the
usual learning opportunities and performs the requested additional
optimizer updates. Four routine saves and the final stop are included in
the training clock. The driver reopens the state, verifies every work
image and both latest learners, replays the deliveries independently and
checks direct reads of the first and last step. It rejects changed work,
prefixes, roots, learner state or learning RNG across arms.

Read optimizer steps and fresh verdicts per hour first. Compare total
save time, CPU, final image length, allocated recovery bytes, sampled
peak and reopen time next. The sampled peak includes setup and readback.
The reopen uses the same process and an unmanaged OS cache. Keep
`live.jsonl` private. It includes the exclusive wall and coordinator
thread CPU nanoseconds for each checkpoint phase. Worker CPU contributes
to process CPU, outside the coordinator thread counters.

## Review a completed trial

From the checkout root, pass the directory printed by the launcher or
the path to its `live.jsonl` file. This report uses host Python and the
standard library. It never opens a save.

```bash
python3 -BS -m scripts.diagnose_storage --live "$work"
```

The report checks the reversed order, revision, settings, completed work,
learner, learning RNG and history across rounds. It divides pooled steps
and fresh verdicts by pooled wall time. It keeps slow rounds and shows
their time outside the five saves separately. Earlier trials support
that residual and the checkpoint phase report.

New trials also record exclusive coordinator phases outside saves. Worker
polling can include waiting for results. A delay outside a save cannot
be assigned to one of its phases. After the learner process exits, the
parent counts allocated files once per inode. It separates standalone
work images, learners, scoring models, archived ranges and manifests.
Post-shutdown journal sizes exclude transient peaks. Where the host
SQLite supports `dbstat`, a read-only inspection breaks down the latest
image by table, including each table's indexes. Those pages are already
counted in the work images. Fixed pages can dominate small trials.

## What changes

The [admission path](../../crates/oeis-core/src/discovery/admission.rs)
keeps the exact compressed delivery digest and the failed payload. The
trial stores each 32-byte value directly, keeps the unique key and uses
an integer primary key for insertion order. The
[learning history](../../crates/oeis-core/src/discovery/history.rs)
checks a singleton snapshot and epoch, then reconstructs each logical
row with its original eight-byte support identifiers. Prefix validation
still reads every step. It borrows the current SQLite values only until
the cursor advances. Opening an aggregate-only history never fills gaps.

The [checkpoint writer](../../src/oeis_learn/state.py) times live step
checks, ledger freeze, backup, verification of the older image, fallback
and new image, archive construction and range readback separately. In
the two-worker arm, up to four 64 KiB input blocks are queued or running.
Workers compress and sync private files. The owner installs each unique
range in order, syncs the manifest and directory, then independently
reads and verifies the ranges. The two latest complete work images stay
standalone. Retirement still follows durable marker publication.

Checkpoint and migration digests consume the original contiguous CPU
bytes in logical order, including when checking each independent model.
The NumPy bridge exposes those bytes directly when available. The
fallback converts at most 64 KiB of tensor data at a time. Existing
model and continuation digests retain their encoding. All trial arms
share this implementation. Compare builds separately to measure its
effect on training or restoration.

## Decision

Keep the experiments off by default. This small diagnostic cannot
establish throughput or latency margins. The larger matched training
and [recovery workloads](contracts/measurement.md) still need calibrated
measurements, including late throughput, high churn, cold restart and
all retained state. More concurrent writes can cost additional CPU.
Do not infer whole-archive savings from the two affected tables.

## Current trial status

Use the [recovery disposition](recovery.md) for build isolation, supported
readers and the release order. The live layouts remain disposable.
A normal run creates the original receipt and step tables. The CPU tests
exercise each representation for correctness. The commands above are
for later approved experiments while the T022 hold remains in force.

The parent now polls the state directory only. Catalog, answer oracle,
logs and readback tools are outside that total. Samples contain elapsed
nanoseconds, allocated bytes, available device bytes, logical bytes, open
unlinked bytes found for the coordinator and its process write counter
when available. The last counter includes diagnostic I/O. Sampling CPU
is separate from coordinator CPU. For timed sustained runs the report
also isolates the active interval and peaks observed inside each routine
save. A null peak means the poll missed the save. Independent device
deltas include unrelated activity. Neither observation proves a true
instantaneous maximum or identifies every child scratch file.

## Visible results after restart

The [historical screen experiment](https://github.com/grugnog/oeis-learn/blob/cde49ac2d9aa4bd978413a4f1bf62a86636fae1e/specs/010-reduce-discovery-storage/screen_probe.py) used the `cde49ac2`
checkout and CPU wheel. Its command was
`PYTHONPATH="$PWD/tests" python specs/010-reduce-discovery-storage/screen_probe.py "$work/screen"`
with a fresh directory. Twelve alternating pairs per case
compared the existing shared execution pages with a second persistent
result in an 8 MiB tested cache. Each result packs survivors into groups
of up to 64. The comparison includes visible answers, order and origin
scores. Restart here reopens the stores and index in the same process.
One first-use compilation outlier remains in the observations.

| Matches | Initial CPU µs, existing / added | Warm CPU µs | Reopened CPU µs | Added logical bytes |
| ---: | ---: | ---: | ---: | ---: |
| 256 | 1,727 / 2,154 | 300 / 36 | 442 / 128 | 4,678 |
| 1 | 1,612 / 2,491 | 222 / 22 | 375 / 108 | 1,940 |
| 0 | 1,715 / 2,294 | 244 / 25 | 371 / 117 | 2,115 |

These are medians of first calls and eight repeats per first opening.
Every initial screen used 15 guest calls. All subsequent screens used
zero on both paths. The extra record skips match construction at a
cost of about 0.4–0.9 ms on the initial miss. It would take several
repeat requests per key to repay that cost, depending on fan-out.
SQLite allocation and eviction could raise it further. Production reuse
at the same complete key is unknown. Retain shared execution without a
second durable screen. The [cross-process test](../../tests/test_shared_execution.py) checks that shared
answers cannot grant credit to a different recipient.

## Terminal attempts and diagnostics

Run the [receipt comparison](quickstart.md#local-retention-and-recovery-checks)
in a new private directory. The final comparison used four independent
rounds at `cde49ac2`, two in each order, one fresh process at a time.
An earlier eight-case pass changed keys and payloads together. The
nine-case pass below adds a binary-key control retaining full failures.
Only the latter pass is used here.

Six unique deliveries included three failed attempts, two with known
terminal outcomes. The other three were runnable, including a miss and
shared origins. The fixture retries both a failure and a fit, changes
the outcome or input under a reused identity, reopens its save and
checks subsequent learning. Independent code reconstructs the delivery
bytes and evaluates the visible and qualification work. Source and work
digests agreed across all 36 runs. No disabled, inaccessible or full
store accepted a new sample. No expired sample was returned. Cleanup
was idempotent in all nine cases.

CPU medians are milliseconds for the local operations. Read checks
include offers, verdicts, reviews, counts and steps on the reopened
database. Restore includes a new runtime. Wall maxima are the slowest
of four observations, too few to estimate a stable tail. Peaks are
median sampled allocated MiB for the disposable state.

| Setting | Admit | Retry | Read | Save | Restore | Cleanup | Max wall ms, admit / save / restore | Peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text keys, full payloads | 9.60 | 6.13 | 6.54 | 69.96 | 124.13 | 0.12 | 21 / 92 / 329 | 6.02 |
| Binary keys, full payloads | 10.03 | 5.61 | 3.90 | 67.75 | 146.49 | 0.09 | 11 / 106 / 363 | 5.96 |
| Reduced, capture off | 10.30 | 3.91 | 3.81 | 55.60 | 118.79 | 0.09 | 12 / 90 / 269 | 6.14 |
| Reduced, 24 h | 11.14 | 4.20 | 4.42 | 54.54 | 114.91 | 0.58 | 14 / 77 / 474 | 6.07 |
| Changed to 31 h on restart | 11.46 | 4.14 | 4.52 | 67.16 | 113.77 | 0.42 | 18 / 90 / 288 | 6.00 |
| Expired | 11.32 | 3.71 | 3.06 | 55.84 | 114.34 | 0.22 | 17 / 98 / 316 | 6.15 |
| Full | 14.85 | 4.50 | 3.26 | 68.64 | 144.51 | 14.52 | 24 / 93 / 314 | 7.16 |
| Removed | 13.75 | 4.81 | 5.63 | 64.39 | 142.53 | 0.11 | 17 / 88 / 310 | 5.99 |
| Inaccessible | 9.16 | 4.59 | 3.56 | 58.59 | 122.87 | 0.09 | 17 / 76 / 300 | 6.08 |

Both full controls retained 1,104 compressed failure bytes. The trial
retained 351 for the unclassified attempt and the two protected
commitments. Only the 351 counts raw compressed payload bytes.
All receipt tables and indexes still took 4,096 bytes each. Total
allocated file bytes at stop were 4,743,168 for the text control,
4,751,360 for both binary variants without capture and 4,755,456 for
the default trial. The raw reduction therefore produced no page saving
on this small fixture. The fixture cannot establish retained growth
rates on a long mixed workload.

Default capture wrote three examples totaling 1,136 bytes, 8,192
allocated including the directory. It took 0.84 ms more median CPU at
intake than disabled, with both gains and losses across paired rounds.
At the 1 MiB budget, two cleanup passes cost 14.52 ms in total by median.
The application skips capture and defers cleanup on inaccessible paths.
Tested clock reversal, a torn write and pressure likewise leave scientific
work intact. Lowering the lifetime changes future captures only.

A reduced commitment can reject a changed retry but loses the ability
to print arbitrary input detail after examples expire. No fitted
program, pending operation, successful or failed qualification,
comparison record, existing failure payload or historical scoring
asset is eligible for that reduction. The diagnostic file has no
authority over admission, eligibility, replay or restoration. See
[retention policy](contracts/retention.md) for exact field coverage.
