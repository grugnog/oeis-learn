# First restart on a private copy

> **After the exchange.** The current tree supports SQLite working state
> with sharded Parquet history. See [current commands](quickstart.md#current-command-map)
> and [results and outstanding evidence](results.md#post-exchange-cleanup).
> Historical commands and comparisons below belong to their recorded builds.

The [first restart](checkpoint-investigation.md#starting-evidence) passed.
The trial copied one intact generation. It checked the rollback inventory
in place but omitted that tree from the copy. It cannot test independent
fallback, peak allocation through the production save or sustained
growth. The operator retired the separate format-6 restore check. See the [remaining recovery evidence](results.md#recovery-and-cleanup-boundary).

For reproduction, use this check **only after separate approval and successful installation** at
`$WORK/new`, followed by permission for this short training exercise. Keep the
original run stopped, the installation idle at generation 1 and the independent
backup intact. Keep the [original migration checkout and image](quickstart.md#later-operator-decisions)
in place for inspection and retry. The first restart needs no pull, rebuild,
installation, launch selection change or network access.

Run the following command from a separate checkout of this branch with
`scripts/verify_migrated_run.py` and `scripts/collect_migration.py` together.
Set `WORK` to the exact private migration directory. The `--approved-copy`
flag authorizes only this exercise. It takes no value. The verifier checks
that the installation and migration receipts agree under lock, then pins
that identity for the copy. Only the original installation and its retries
require the independently reviewed digest from the operator.

```bash
python3 -B scripts/verify_migrated_run.py "$WORK" --approved-copy --device hip
```

The host needs Python 3, Podman, crun and access to `/dev/kfd` and
`OEIS_RENDER_NODE` (default `/dev/dri/renderD128`). Use the recorded local
`storage-comparison` image by immutable ID. It inherits the same workstation
PyTorch, ROCm and PyArrow packages as the runtime image. The command checks
its revision label, installed wheel, Python and native modules, storage reader
and migration drivers. It never selects a new image or a different backend.
Only the training container receives the GPU. The explicit `--device cpu`
route omits both device mounts.

## Space and isolation

* The output is a new private `oeis-restart.*` directory beside `WORK`.
  Set `OEIS_STORAGE_ROOT` to an existing direct directory on another volume
  for additional capacity. It must be outside the migration workspace, original
  state and catalog. Keep `OEIS_RESERVE_BYTES` set for any higher operator floor.
* The operator lock, original writer lock, new publisher lock, request
  directory and recovery inventory stay pinned through the check. The command
  rejects a different preflight, changed or advanced installation, indirect
  files, pending switch, active writer or unsettled journal. It checks the
  original approved marker, rollback hashes, catalog inventory and originals.
* A network-disabled CPU container reads the installation and catalog through
  read-only mounts. It copies the generation 1 marker, watermark, frozen SQLite
  image, learner, Parquet shards, prompts, request inbox and receipts into
  private storage. The original state, stage, rollback tree, live SQLite files
  and caches stay out of this copy. Training sees only the private trial,
  the read-only catalog, the script and the pinned runtime.
* The allowance includes twice the selected files rounded to filesystem
  blocks, four additional work images for live state, restore overlap, journal
  and scratch, and 768 MiB for caches, temporary files and short growth. The
  inode check covers twice the file count plus 256 where the filesystem
  reports a limit. The reserve preserves the applicable recorded floor,
  operator request, 10% of currently available space and twice the largest
  indivisible copy, whichever is highest. Existing files already reduce
  available space. Keep other large writers stopped. This allowance is an
  estimate. Live checks run during copy, before training batches, before the
  save and around the fresh restore.

## What counts as success

The real coordinator restores the approved learner, pending work and evidence.
One fast fitter, one solver and one check worker use the reference writer,
64 proposals per batch and a training batch setting of 32. Optional maintenance
and attempt samples are off. The coordinator stops intake once a worker has
completed a task and the learner has advanced. It checks a limit of 64 batch
calls or 60 active seconds between batches. A batch can overrun that time.
Copying, restore, save and full evidence checks can take much longer on the
complete archive.

The coordinator uses the normal checkpoint path once. A fresh Python process
reopens generation 2 with its workers and verifies every imported evidence
block. Success requires the original generation as parent, the other evidence
slot, the same run, catalog, policy, event count and history digest, and the
exact saved marker and weights on reopen. The weights must change, examples
must increase and model, optimizer and verified learning steps must advance
together. A fallback, new worker failure, source error, storage pressure or
missing progress stops the check.

The private report also carries a single set of `observations`. First
open includes the initial reconciliation. Save records wall and process CPU
nanoseconds, the available phase times and file and verification counts.
Fresh-process time includes interpreter startup, restore, evidence checking,
snapshot comparison and shutdown. The pinned image predates the separate
live-root timer. Its inclusive workflow still pays that cost. Missing phases
stay absent. These observations help explain a slow check. They do not
substitute for a mature five-save series or matched performance trials.

Return only **`restart.json`** from the printed directory. Inspect the process
exit and require `status=complete` and `phase=verified`. Keep terminal output
private. A handled interruption or failure after starting can leave a short
failure report. A hard kill can leave scratch or no report. Preserve ambiguous
files, check free space and resolve the reported cause before any separately
authorized retry in a fresh directory. The script disposes of its own trial
on normal exit. No learning from the copy transfers to the installed save.
Keep live cutover, sustained training, timing acceptance and adoption open.

## Local CPU evidence

[T404 tests](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/tests/test_verify_migrated_run.py) exercise refusal,
locking, changed files, pressure, interruption and incomplete results. The
local T405 run reused the 640-event disposable installation and release wheel
from [Phase 23](convergence-migration.md). A first attempt refused to copy
with 944,369,664 bytes available against 819,945,472 additional bytes and
131,762,586 reserved. With space available, one fast worker completed a job
and two optimizer updates used 57 examples. The model version and verified
learning step moved from 2 to 4. Generation 2 reopened in another process
with the same 640-event history and the alternate shard slot. The source
inventory was unchanged.

The final script also refused under pressure with 902,942,720 free bytes.
After clearing only disposable local pytest directories the check passed
with 1,179,475,968 free bytes and the same reserve. The 2,273-byte report
recorded 5.71 s for opening, 0.60 s for the save and 6.65 s for the fresh
process. It counted 640 verified events, five blocks and 34 template keys.
We observed one fast completion and the same two steps on 57 examples.
These times exclude preparing the private copy. No timing threshold was
applied to the result.

The local adapter used Docker, the recorded CPU image ID and read-only
wheel and driver mounts. It rebound only the temporary workspace pins for
the disposable copy. The small CPU image lacked the workstation revision
label. The Podman invocation, workstation image label, HIP device path,
full archive capacity and elapsed times remain unverified. This exercise
does not change [the release holds](validation.md).
