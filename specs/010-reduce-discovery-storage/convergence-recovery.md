# Recovery decisions and outstanding checks

## Workstation state and next action

Keep the original format-6 publication and the installed generation 1 stopped.
The operator completed [three private three-save runs](checkpoint-verification.md)
using the same installation. Preserve the migration workspace, local image, catalog, pins,
external review, rollback data and previous reports. Do not repeat preparation
or installation. Each candidate ran on its own copy. See the
[release review](results.md#release-review-after-phase-34) for the limits
of that evidence.

| Revision | Evidence and its limit |
| --- | --- |
| `18b930e4` | Producer of the format-6 source. Earlier reviews used `f722d1cf`, which has identical runtime code. The first admitted representative owns the solution tag. A subsequent training winner may have a different assignment. |
| `f4f81606` | Completed [checker study](convergence-migration.md#workstation-evidence-and-operator-choice) on a sample. |
| `fde6f6ad` | One preparation, [review](migration-review.md), installation and [private first restart](first-restart.md). The installation still starts at generation 1. |
| `a79cfa9e` | [Synchronous series](checkpoint-investigation.md) and complete imported-history audit. The trusted receipt identifies this exact report and installation. |
| `791c3c89` | [Fixed-worker series](checkpoint-overlap.md) recovered generation 7. Its 125 concurrent updates out of 143 and 938 seconds paused describe a different workload from the synchronous series. |
| `47b5ddf7` | Automatic sizing worked in the CPU rehearsal. The [workstation attempt](checkpoint-costs.md#diagnosing-a-stopped-trial) stopped after 1,472 seconds before restart. The last 89 updates in 300 seconds and minimum 654.3 GiB free do not identify the cause. |
| `d1ac9a27` | Local diagnostic rehearsals. An injected evaluation exception tested reporting. It supplies no diagnosis of the workstation failure. |
| `15faa4f5` | The next automatic run stopped on one [short catalog entry](checkpoint-costs.md#diagnosing-a-stopped-trial) while generation 2 was still pending. The run ended before publication. |
| `5c8f0265` | [Corrected retry](checkpoint-costs.md#diagnosing-a-stopped-trial) in a separate checkout. The CPU rehearsal passed. The [HIP report](checkpoint-followup.md) verified generation 5 and a further update. |
| `2e569726` | [Repeat with the Phase 33 implementation](checkpoint-verification.md). Generation 5 verified, fresh update passed. Foreground savings and first rotation pressure motivated Phase 34. |
| `4c062214` | [Phase 34](checkpoint-verification.md#why-generation-3-matters) verified generation 5 and resumed learning. The first retirement finished sooner. The full-size trials always used an intact newest pair. |

The [generation 48 census](convergence-migration.md#workstation-evidence-and-operator-choice)
found 107 **waiting**, zero dispatched optional probes. Their retirement
required the specific opt-in and earned no credit. Mandatory work included
98 fast and six solver jobs, five visible and eight cross-admit jobs, one
transfer and four buffered pages. The 117 unknown proposal versions describe
jobs already counted. Preserve the distinction between a missing supplier,
an unavailable winner ordering and an authenticated empty ordering.

## What changed

- Capture records the parent, watermark and marker inventory. Both save paths
  require the original owner, directory, lock identities, authenticated marker
  bytes and unchanged dependencies at publication. An abnormal close joins
  the verifier without advancing the marker. A normal stop quiesces workers
  first and preserves outstanding work and timeout receipts in the exit save.
- The worker checks the captured pair under a shared pin. Only the coordinator
  can restore the learner, export scores, publish or retire files. Separate
  capture, commit, settlement and next-update records expose both pauses.
  The final durable clock includes any measured settlement stall.
- An independent historical failure can defer retirement even after a valid
  pair commits. Verify the full chain, physical frame owners, prompt references,
  scores and replicas under the exclusive pin. Retain exact identities for reuse.
  A changed asset needs a new proof. Original bytes awaiting retirement remain
  charged. Interrupted stages and partial packs need positive ownership.
  A missing attribute preserves the object. Under the pin, group each orphan
  pack with its marker first. A retry can reconstruct from a verified original.
- The migration reader cross-checks admissions and solution attribution.
  Statistics alone cannot establish winner identity. The external collector
  reconciles credits, support, supplier provenance and mandatory totals even
  without a recount. These checks apply to source review. They leave the
  installed data, its historic evidence interpretation and rollback untouched.

## Performance decisions and dependencies

Keep full frozen-image integrity, foreign keys, imported prefix, references,
publication, membership, training and fallback checks. The foreground still
seals live roots, copies SQLite and captures the learner. The verifier reads
the new image, checks prior authenticated inputs and prepares replacements.
Reusable selectors cover only exact immutable inputs within their capacity.
The compact offer key avoids formatting the full view on unchanged saves.
A change still requires the original public evidence calculation. The
coordinator retains a restore probe and any compact score export. A reader
can delay physical reclamation. Exit publication remains synchronous.

Keep the [rejected partial checks and split peak regression](checkpoint-investigation.md)
and [different paired CPU medians](checkpoint-costs.md#matched-scheduling-checks)
as evidence. T375 and T394 concern measured excess work. Removing integrity
checks because they take time would invalidate the measurement.

| Decision | Evidence still needed |
| --- | --- |
| Checkpoint costs | [Phase 33](checkpoint-followup.md) records T503, T512 and the T515 prototype. The [workstation comparison](checkpoint-verification.md) includes read-ahead and module reuse. Keep both with full checks. T375 and T394 still need matched mature pause, SQL work and learning evidence. They do not authorize weakening integrity checks. |
| T022 and T274 | Resolve the inconclusive same-build rate and tail controls, pairing, workload and calibration issues before interpreting release throughput. An ETA or pause objective cannot fail a useful result. |
| T035, T043, T127 and T275 | Reconcile independent engine and geometry comparisons on held-out, equal-work inputs, including import, recovery, skew and peak storage. Preserve the difference between the generic control and the four checkers selected for this workstation. |
| T058, T081 and T116 | Compare representative live work, load, pressure and endurance, including routine saves, synchronous exit and restart. Retain the reference result and failed or incomplete comparisons. SC-006 stays optional. Historical lookup latency is diagnostic. |
| T082, T276 and T426 | Reconcile the **one existing migration** against the approved stage and installed identity. Still require per-device peaks through the next save, independent fallback and continued learning, relocated recovery, preserved original files and a supported 24-hour growth horizon. See [what each observation covers](results.md#recovery-and-cleanup-boundary). |
| T352, T397, T427–T456, T083 and T175 | [Phase 26 preparation](cleanup.md#phase-26-preparation) covers independent CPU checks and retirement of the completed count study. Verify outstanding dependencies before further retirement. Finish module separation, rerun validation and publish the selected defaults, limits, backups and release instructions. |

## Branch reconciliation

[PR #91](https://github.com/grugnog/oeis-learn/pull/91) stayed at
`010-reduce-discovery-storage` on `fde6f6ad` so a pull could not change
the protected launchers during preparation or installation. Phases 24–34
are on `010-phase-24-local`. The stopped copy is authenticated by local
`pins.json`, the original image digest and protected files.

Before a separately approved fast-forward, check `git worktree list --porcelain`,
the launch directory, running commands, image and rollback paths on the
workstation. If an in-place checkout still tracks the PR branch, preserve
a clean detached checkout of the exact pinned revision at the required
path and verify the pins before moving any ref. If already detached,
verify its HEAD and clean status. Keep unfinished trials on their own
recorded revisions. Fetch both tips, confirm the PR still has the expected
base and `git merge-base --is-ancestor` succeeds, review the entire range
and CI, and use only a normal fast-forward. Stop on divergence or an
unexpected checkout. Advancing the PR authorizes neither training cutover
nor closure of T022, T082/T426, T274–T276, T375, T394 or Phase 26.

## Local validation

The following rehearsals and component tests predate Phase 33. See
[the follow-up](checkpoint-followup.md#validation-and-limits) for the
subsequent wheel, controller, recovery and timing checks.

The production-format and synchronous private controllers ran against
a separately installed CPU wheel and disposable copies of the same
640-event local installation. The Docker adapter mounted the wheel and
selected the local test identity. It checked the original inventory before
and after each exercise. It did not test Podman-specific timeout flags,
HIP, production archive capacity or workstation rates.

| Exercise | Result |
| --- | --- |
| Automatic worker sizing, normal CPU clock | Three periodic cuts, two rotations, five optimizer updates and zero updates fully inside verification. Synchronous exit, exact fresh generation 5 and another update passed. |
| Delayed verifier, earlier development build | A deliberate nine-second delay exercised positive overlap. Thirteen of 19 updates completed entirely during verification. This is an accounting test. |
| Synchronous control | Five saves, 11 updates, fresh generation 6 and the complete local imported-history audit passed. |

The first rehearsal exposed a controller bug. Unpacking the SQLite cursor
directly returned a one-element row. The controller now reads the scalar
from the frozen work image after the timed pause. Using the live connection
would count offers arriving during verification. The two earlier HIP reports
passed the previous-format readers again. The reviewed installation, initial
snapshot, report digest and producing revision are unchanged. The updated
reader and native pins cover the actual candidate sources.

## Isolated checks on CPU

Timing used the installed release extension after the parallel tests stopped.
The local filesystem and processor differ from the workstation. Treat these
as component measurements only.

**Learner export.** The following command alternates hashing a complete
CPU bundle and looking up its previously checked identity seven times per
size. The synthetic bundle has one quarter weights and three quarters
optimizer data. Both paths deserialize and export the same weights. The
test reads back the export. This isolates the I/O portion of the operation.
The table reports medians in milliseconds. The last three columns are
from the reuse arm.

```bash
python scripts/checkpoint_scale.py --learner-mib 1 8 32 --repeat 7
```

| Bundle bytes | Full hash | Recheck identity | Deserialize | Write weights | File sync |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,050,341 | 1.57 | 0.040 | 0.42 | 0.55 | 1.82 |
| 8,390,373 | 12.06 | 0.067 | 0.79 | 4.54 | 3.67 |
| 33,556,197 | 43.70 | 0.089 | 1.10 | 11.93 | 4.81 |

One extra digest pass read the full bundle each time. With the verified
receipt it read zero bytes for hashing. Limit reuse to the exact score
source under the shared pin. A changed inode or changed bytes caused a new
read. Loading the old learner, writing compact weights and syncing remain
necessary. This does not estimate the fraction of a HIP save spent hashing.

**Offer invalidation.** A disposable in-memory reconstruction used 64,000
keys, 5,000 shared profiles, separate evaluation references and distinct
32-byte owner identities. A whitespace change to the equivalent view
selected the original projection path. Ten alternating pairs measured
median wall time of 160.45 ms for the view and 57.04 ms for compact
inputs. Median process CPU was 160.32 and 56.45 ms. Changes to owner,
target, profile, audit identity, profile data or evaluation reference each
invalidated the key. Only the exact known schema can use the shortcut.
The public digest and membership proof still use the original semantics.
The [automatic run](checkpoint-followup.md) reached 1,776,534 receipts,
leaving 58,474 slots under the former limit.

**Changing learners.** The following three matched pairs used temporary
in-memory filesystem storage, four saves per arm, ordinary worker
completions and a synchronous stop. All six runs reopened generation 6,
reached nine steps and agreed within each pair on the learner, random
state and continuation. Each arm completed four fast and four evaluation
jobs. Wall time includes shutdown. Routine pause sums capture and
settlement over the four cuts. All times are seconds.

```bash
python scripts/checkpoint_scale.py --events 256 --shape distinct \
  --saves 4 --overlap-updates 2 --repeat 3
```

| Pair | First arm | Sync wall | Periodic wall | Sync pause | Periodic pause |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Synchronous | 2.347 | 1.896 | 1.487 | 1.097 |
| 2 | Periodic | 1.889 | 2.623 | 1.250 | 1.468 |
| 3 | Synchronous | 2.568 | 2.000 | 1.776 | 1.046 |

The sign reverses in pair 2. These are parity tests with variable local
timing. They cannot establish a rate gain, attribute a change to hashing
alone or resolve calibration on HIP.

## Regression coverage

The workspace Rust tests passed (136), as did the PyO3 library tests
(28). The parallel Python run passed 1,887 cases and exposed two stale
fault injections. Both intercepted the old replace operation after
publication had moved to a no-overwrite rename. The corrected tests
intercept the actual marker publisher. All five interruption points
passed with the same exact next-draw assertions.

The installed release wheel passed 167 focused checks, both additional
process-death cases, 67 worker transport and dispatch checks in isolation,
46 serial tests including the 8,193-obligation endurance case, offline AMD
kernel compilation and five interpreter checks. These groups overlap.
The broad run preceded the final refinements. Targeted, serial and kernel
checks used the final application sources. All changed Rust files pass
formatting checks. Workspace-wide formatting still reports differences
in six unchanged files under `crates/oeis-core`.

The application sources in this series matched `62f68810`. Subsequent
commits updated the controller, application and pins. Repeat the identity
checks on the published tip before using the workstation procedure.
