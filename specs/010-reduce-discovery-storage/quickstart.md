# Validation guide

## Current command map

The one-time import and directory exchange are complete. The operator
reports the selected save at `~/oeis-state`, the original at
`~/oeis-migration.ZWnrAr8O/new` and the catalog at `~/oeis-corpus-001`.
Training is stopped. **No migration or directory exchange is due.**
Keep the original, the installation receipts and the matching catalog.
See [what was verified](results.md#post-exchange-cleanup) and
[which tools were retired](cleanup.md#retired-and-retained-components).

### Operating a current save

* Keep the entire save together, including `history/`, `recovery/`,
  `prompts/`, the inbox and the installed evidence. Copy only while stopped.
  Keep an independent backup. A formal rollback returns to the saved cut
  and cannot merge subsequent training.
* See [workstation operations](../../README.md#workstation-operations)
  for normal training, monitor, rebuild and shutdown, and
  [profiling](../../README.md#profiling-a-stopped-run) for opt-in analysis.
  Profile a private copy. Preserve the last usable save if verification fails.
* For CPU use, install `.[storage]` (PyArrow 27). Check `oeis-learn status`
  and `oeis-learn history` with `--state "$RUN"`. The latter verifies the
  chain and identifies prior readers. Use each epoch's own build for its
  historical reports. Use `score-model --state "$RUN" --generation N` on
  current evidence. Older generations need their actual retained weights.
* `oeis-learn cleanup --state "$RUN"` inspects recovery dependencies.
  Review first. Only an explicit `--apply` reclaims verified unreferenced
  recovery files. Never delete individual shards or pages to fix pressure.
  `oeis-learn repack --state "$RUN" --destination "$COPY"` builds a
  separate copy. Verify both usable recovery points and the history before
  retiring the original. See [retention](contracts/retention.md).

### Storage diagnostics

From the repository root with the current wheel installed, use
`python -m scripts.profile_storage "$RUN" --stopped-databases` for a
stopped inventory of the standalone working databases, including
`executions.sqlite` when present. Keep sidecars intact. Stop the writer
cleanly before inspection. The growth profiler counts physical allocations
once across hard links. Pinned bytes describe a subset held by recovery.
If the profiler cannot verify those dependencies, it reports unknown pins.
Free space cannot be inferred by subtracting pins from allocation.

Use `python -m scripts.diagnose_storage --progress "$JSONL"`
for a training log or its directory. This reads progress without opening
live databases. For a proposed catalog activation, save the estimate
below as JSON. Run `python -m scripts.storage_forecast "$ESTIMATE" --template`,
complete the observation file and repeat with `--observations "$FILE"`
in place of `--template`. The forecast is advisory.

### Future catalog activations

Use [the workstation wrapper](../../README.md#format-boundary) or this
CPU sequence with an existing **current** publication. Use the same
absolute paths, binary, catalog versions and options throughout. Allow
space on the stage, destination and scratch filesystems. Stage and destination
share a filesystem. The target must be separate from every input.

```bash
WORK=$(mktemp -d "$HOME/oeis-activation.XXXXXXXX")
args=(--state "$RUN" --catalog "$CATALOG" --stage "$WORK/stage"
      --destination "$WORK/new" --workers 1)
# When changing catalogs add this before the estimate
# args+=(--previous-catalog "$PRIOR")
oeis-learn migrate "${args[@]}" --estimate
oeis-learn migrate "${args[@]}" --preview >"$WORK/review.json"
```

The default is one checker. The prior workstation selected four.
The wrapper accepts `OEIS_CHECKERS` and `OEIS_RESERVE_BYTES`.
Review [capacity and uncertainty](capacity.md), including unknown peaks,
simultaneous copies, later saves and [growth](../../scripts/storage_forecast.py).
An estimate confers no permission to install. On space pressure stop,
free unrelated space and resume with `--preview --resume` on the same
private workspace. To recover a missing preview report, use
`oeis-learn migrate "${args[@]}" --preview --resume >"$WORK/recovered.json"`.
A sealed stage is authenticated again against its original inputs. Resume
checks the private scratch inventory and finishes any pending retirement.
If that fails, keep both directories and resolve the reported error before
retrying. Successful recovery returns the same digest. Installation still
requires explicit approval.

Check the pending blockers, eligibility changes and membership export
before using `oeis-learn migrate "${args[@]}" --apply "$REVIEWED_DIGEST"`.
The current implementation authenticates staged v2, geometry, modules
and inputs. A retired build must finish its own stage. Keep every
predecessor until recovery is independently established.

Exact template counts remain the default. Only the direct CLI's explicit
`--template-count estimated` opts into the bounded estimator for the next
epoch. Repeat the choice on apply. The estimate can decrease, has no
per-run accuracy guarantee and cannot recover exact new membership.
Retain the exact predecessor for rollback. This option changes reporting
only. Diagnostic samples default to 24 hours and can be disabled with
`--attempt-sample-hours 0`. Durable counters and replay remain available.

## Archived procedures

Reproduce earlier measurements in a separate checkout at the recorded
build. These links open the final pre-cleanup guide. Each study has its
own inputs and dependency versions. The importer ran at `fde6f6ad`.
The archive reader belongs to the producing revision. Never repeat the
swap, installation or an old trial on the selected directory.

### Workstation checker study

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#workstation-checker-study)

### Read-only format-6 preflight

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#read-only-format-6-preflight)

### Legacy loop probes

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#legacy-loop-probes)

### Guarded preparation

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#guarded-preparation)

### Later operator decisions

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#later-operator-decisions)

### Use the default state directory

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#use-the-default-state-directory)

### Optional full-size loss exercise

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#optional-full-size-loss-exercise)

### Rehearse on the stopped workstation

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#rehearse-on-the-stopped-workstation)

#### Reading the rehearsal

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#reading-the-rehearsal)

### Before scheduling a full migration

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#before-scheduling-a-full-migration)

### CPU diagnostics

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#cpu-diagnostics)

## Observe compact saves on CPU

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#observe-compact-saves-on-cpu)

## Size the archive from observed aggregates

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#size-the-archive-from-observed-aggregates)

## Compare long histories on CPU

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#compare-long-histories-on-cpu)

### Run the 401,000-event comparison on the HIP workstation

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#run-the-401000-event-comparison-on-the-hip-workstation)

## Compare real format-6 samples and trace HIP

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#compare-real-format-6-samples-and-trace-hip)

### Collect an independent format-6 sample

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#collect-an-independent-format-6-sample)

## Count historical reads during training

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#count-historical-reads-during-training)

## Check individual training operations

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#check-individual-training-operations)

## Establish the comparison inputs

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#establish-the-comparison-inputs)

## Validate the staged candidate on disposable copies

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#validate-the-staged-candidate-on-disposable-copies)

## US6 — Check a staged reporting transition

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#us6--check-a-staged-reporting-transition)

## Local retention and recovery checks

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#local-retention-and-recovery-checks)

## US5 — Decide whether the candidate keeps pace

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#us5--decide-whether-the-candidate-keeps-pace)

### Local checkpoint overlap check

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#local-checkpoint-overlap-check)

### Private HIP checkpoint overlap check

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#private-hip-checkpoint-overlap-check)

### Short private checkpoint check with ordinary workers

[Archived instructions](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md#short-private-checkpoint-check-with-ordinary-workers)
