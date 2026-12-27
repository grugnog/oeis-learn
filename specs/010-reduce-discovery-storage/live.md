# Live storage and checkpoint experiment

The normal writer still creates the original tables and archives older
images serially. The experiment creates disposable CPU runs. Never use
its layout selector on a training save. It does no conversion and makes
no claim about older binaries opening an experimental database.

## Run the comparison

On the workstation, run the [Podman launcher](../../scripts/pilot-storage.sh)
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
