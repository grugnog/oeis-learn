# Storage cleanup decisions

## Retired and retained components

The operator confirmed the stopped directory exchange and retired support
for opening format 6 in this tree. [Phase 26](tasks.md#phase-26--cleanup-after-verified-installation)
therefore closes code retirement separately from the outstanding
[release measurements](results.md#post-exchange-cleanup). No deletion of
a user's files, old installation, image, study, catalog or backup is implied.
PR #91 now includes the work from `010-phase-24-local` through `f19ca306`.
Use `010-reduce-discovery-storage` for the consolidated implementation.

| Component | Disposition and reason |
| --- | --- |
| Import from format 6 | Removed the Python and Rust source readers, legacy proofs, loop-probe handling, job conversion, preflight, calibration, installer and exchange utilities. The operator accepts retrieving the old builds from Git. Preserve `18b930e4` for the source and `fde6f6ad` for the one completed preparation and installation. |
| Current catalog changes | Keep one preview, resume and digest-approved activation path with the same locks, checkers, cold restore and publication checks. SQLite owns working state and the index. Parquet owns immutable imported history. Existing unactivated publications can still start a new epoch. Both states occur in real runs. |
| Historical readers | Remove SQLite-only cold history, expanded publication and the direct pilot reader. Keep the inventory, digest and byte checks of embedded predecessor assets. The installed chain includes epoch zero. `history` can authenticate those files without interpreting an old database. Keep validation of already converted fit requests and unknown model versions until every reproducible save is independent of them. |
| Live training | Delete trial schemas, binary and terminal receipt switches, shared-step experiment, instrumentation, alternate data creation and their selectors. Retain durable pending and failed work, exact ordering and failed-transaction tests. The normal SQLite and tensor operations are shared production code. |
| Checkpoints | Write standalone work images and retain paired fallback. Remove experimental split writers and comparison-only save, generation and restore paths. Preserve readers and pins for historical range manifests, repack, independent verification and explicit retirement. A digest shared with a standalone image cannot prove a range's files exist. Removing those readers would strand supported historical checkpoints. |
| Analysis | Delete comparison, transfer-study, DuckDB scanner, read-mix and workstation control suites and one-off restart, probe and audit launchers. Retain normal progress, retention, disk and growth inspection, `profile-hip`, CPU and accelerator support and the three decoder implementations. Profiling measurements belong to the selected runtime. |
| Reporting | Exact template membership remains the default. Keep explicit estimated reporting, its transition receipt and prior exact history. This is a supported operator choice with different semantics. Remove synthetic trial switches. The estimate cannot restore exact later membership. |
| Deferred alternatives | Do not pin an analytics engine into training. Keep PyArrow as the optional CPU storage dependency and in the workstation image. Newly initialized CPU runs can omit it. Loaded Parquet evidence, activation and verification need it. |

### Phase 37 review

* A preview can be complete even if its caller lost the result during
  scratch retirement. Resume can recover that result. The install path
  requires the operator's digest and rechecks the stage under lock.
  The [current commands](quickstart.md#future-catalog-activations)
  replace instructions for the old trial tools.
* Readers resolve an installed audit through its exact occurrence ordinal.
  A projection is sufficient for ranking. Opening the audit also requires
  the matching shard record and original owner. Tests of mutable schedules
  use separate fixture records. Installation tests exercise real shards.
* A fresh run has plain active tables. Activation creates the compact
  version 2 layout directly. Retired intermediate layouts are rejected.
  The normal wheel keeps the thread-local decode counter disabled by
  default. Tests enable it to detect expensive scans of unrelated records
  against the same native library that ships.
* The verifier receives a captured generation and returns its proofs,
  dependencies and retirement proposal. The coordinator rechecks the
  live publication before committing and owns all retirement. This
  preserves verification overlap and failure handling.
* Growth reports use the recovery inventory at stopped boundaries.
  Standalone SQLite reports charge indexes to their owning tables.
  Neither inspection runs on the training tick.

### Reproducing the retired controls

[Last pre-retirement checkout](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/quickstart.md) at
`0b0fdab713251a1c4094e5e1c3f477f21480cd4a` preserves the exchange
and study programs, dependency pins and instructions. For example, use
`git worktree add --detach ../oeis-storage-controls 0b0fdab7` outside the
active checkout. Use the recorded Python 3.12 wheel, Rust toolchain,
`test-storage` extra and container targets of the matching study for
historical results. A private stage is tied to the original modules,
wheel, approval and absolute paths. Do not resume it from newer code.
See [the build-specific inventory](#retirement-order-for-study-commands)
and [installation review](results.md#release-review-after-phase-34).
Further measurements would need a separate decision and compatible inputs.
There is no outstanding operator step to repeat the import or open the old run.

The remainder is the dated dependency inventory used to decide these
removals. Earlier holds below describe their respective review cuts.

## Phase 25 checks

Work started at `4c92ec3aa8e2d04f07cbd71b9f2da219fb477c67`. That revision
added only documentation to the `a562490a` wheel sources. The installed
package matched the tracked Python modules byte for byte. Before editing,
158 focused CPU checks passed. We retained one small independent
installation per candidate layout with the producer's approval, ordered
records, status, generation-one replay and source and stage inventories.
The migration inputs for these checks were synthetic.

The [cleaned build](https://github.com/grugnog/oeis-learn/commit/5545b5a739c896c1ac833b50a0189b0fcc378135)
and `a562490a` read each other's installed SQLite and Parquet copies. For
each direction and layout, all five ordered records, status and four
replay results matched exactly. A foreign approval failed without changing
the source, sealed stage or installed copy. The outside-checkout wheel
check covered the guest, native revision, startup and resume. All 63
installed Python modules matched their tracked sources.

A separate 640-event CPU exercise used a local Docker adapter with the
wheel and drivers mounted read-only. It ran preflight, guarded preparation,
collection, inspection, apply and repeat apply. The rollback archive matched
the stopped source byte for byte. The collector distinguished a sealed stage
from a destination already present. It omitted duration for a log with an
unrecognized name and included progress with the supported log name.

The first restart check stopped because the cloud test volume had
804 MB free and needed 929 MB including reserve. Compressing debug test
executables freed space without changing the reserve or approval.
The retry restored the copied pair, completed two optimizer steps on 57
examples and published generation two. A fresh process verified model
version four and the same 640 historical events. Input hashes and the
installation inventory stayed unchanged. This tested the CPU workflow only.

The four operator drivers matched `fde6f6ad` byte for byte. The separate
study fingerprint covers nine driver files and seven fixtures, including
`storage_replay.py` and `storage_variety.py`. The pilot mounts the scripts
and tests read-only. The standalone read comparison is outside that
fingerprint. Keep old study records bound to their original producer.
The main CLI, migration, comparison and diagnostic help matched the baseline.
Only the disposable evidence command's help changed to name its two layouts.

From a clean Git export, DuckDB agreed with the five ordered occurrences
in each sealed study layout, including one pending occurrence. With
transfer enabled and again with it disabled, the read fixture compared
four pages, 88 submissions, six updates and two saves per layout.
SQLite and Parquet agreed on requests, answers and proofs within each
policy. The historical scripts also ran from their archived revision.
Replaying the committed pairs reproduced the same-build upper ratio of
1.0921. This preserves the inconclusive finding.

The installed operation comparison ran separately after the CPU suite,
using 128 rows per group and eight groups per shard. Both the distinct
and repeated inputs passed one warm-up pair and two pairs in opposite
orders. Every pair had equal work digests. This short check establishes
functional parity on the fixtures. It makes no speed claim.

### Local validation on `5545b5a7`

The [CPU groups](../../tests/README.md#cpu) ran sequentially with Python
3.12, an installed release wheel and optional storage readers. Rust used
the locked workspace and the additional PyO3 library configuration.

| Group | Passed |
| --- | ---: |
| Rust workspace | 136 |
| Rust with PyO3 | 27 |
| Parallel CPU | 1,829 |
| Serial CPU, including recovery of 8,193 suspended jobs | 45 |
| Offline AMD kernel compilation | 1 |
| Triton CPU interpreter | 5 |

Triton warned about its default floating-point fusion setting during
offline compilation. No kernel settings changed. These results cover
local correctness. The protected workstation run, T022, installation
approval and all Phase 26 decisions stay separate.

## What depends on what

This inventory compares [the merged starting point](https://github.com/grugnog/oeis-learn/tree/14ddde5e363f8194d209e4d03cd57ccc47c42614)
with [the Phase 24 tree](https://github.com/grugnog/oeis-learn/tree/a562490ae4bcb89344449827537d7c71411de1c2)
across 217 changed files. It follows Python imports and call sites, Rust
bindings and SQL, script dispatch, tests, package inputs and documented
commands. Phase 25 rechecked each removal against the branch, including
PyO3 export names, CLI dispatch, subprocesses, image inputs and file-based
imports. Recheck consumers before the next round of deletions.

| Storage or operation | Present consumer | Intended disposition |
| --- | --- | --- |
| Original format-6 SQLite archive, lineage, learner and scoring assets | Stopped reader, validation of original facts, rollback to producer | Preserve source and independently usable producer. Separate one-time conversion from evidence still interpreted by current readers. |
| Fresh working database and compact active SQLite publication | Admission, queue, mutable training data, live additions, statistics, lookup and checkpoint restoration | Keep. A clean start and an imported start have different initial facts. Exercise both. |
| SQLite index and postings alongside immutable Parquet shards | Selected history, ordered reads, donor lookup, repack and independent recovery copies | Keep together as selected. Test copied saves with no access to the original paths. |
| Compact SQLite **history payload** | Second installed layout, current generic migration default and matched control | No supported installation depends on this payload. Retire the alternate creator, payload reader and selectors after the T275 control and final inventory. |
| `inline` and `shared` standalone study layouts | Early [size controls](import.md), disposable `--evidence-stage` and a test matrix | Removed in Phase 25. Neither was an approved installation layout. Current records still use inline details and shared objects. |
| Expanded conversion, standalone stores and backup trials | Independent control, recovery exercises, installed versus standalone probes | Keep isolated through their last open comparisons. Retire the creation and dispatch code together in Phase 26. Keep small independent expected results and failure cases. |
| Current-to-current activation, selective reads, historical inspection and scoring | Catalog or policy changes, existing history and new discoveries | Keep a single path for each operation. Current activation is also a consumer of the migration modules. |

The workstation is using [the pinned build](https://github.com/grugnog/oeis-learn/tree/fde6f6ad8bd738054c30583b9569f0b97e6d98dd).
It owns the protected paths, image, wheel, four drivers, retry and separately
approved apply. Even deleting one unused Python function can change build
identity. Keep the original checkout and records unchanged. A cleaned build
must reject a foreign approval before writing. It must still open supported
**installed** data independently of that approval. Never repin the stage to
make a test pass.

## Phase 25 removals

Six of the [eight research scripts](https://github.com/grugnog/oeis-learn/tree/a562490ae4bcb89344449827537d7c71411de1c2/specs/010-reduce-discovery-storage)
were retired. One moved to the CPU fixtures. The [operation comparison](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/operation_probe.py)
remains in this directory until the installed comparison is settled.

| Retired path or entry point | Surviving owner and coverage |
| --- | --- |
| `probe.py`, `wasm_probe.py`, `step_probe.py`, `timing_probe.py` | [Original scripts, CSV and commands](research.md#isolating-one-repeated-field). The [estimator test](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/tests/test_storage_comparison.py) uses a fixed distribution with independently derived bounds for both orders. Real publication size and learning history remain covered. |
| `screen_probe.py` and `verification_probe.py` | [Cross-process reuse](live.md#visible-results-after-restart) and [whole-prefix validation](recovery.md#constant-new-work-with-growing-history) retain recipient isolation and first-step tampering after a full page. Checkpoint scaling remains needed for T375 and T394. |
| `read_probe.py` and its dynamic imports | [The shared fixture](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/tests/fixtures/storage_reads.py) owns the CLI and the tests. It compares ordered requests and answers, including deliberately cold reads. See the [read commands](quickstart.md#count-historical-reads-during-training). |
| Raw study arms in `evidence_store.py` and `scripts/profile_storage.py` | The disposable stage accepts SQLite and Parquet. Rejection of the old names precedes creation and resume. Packed indices, Parquet detail, current sharing and the independent expanded control remain. |
| `format6.validate_order`, `format6.audit_digest` and a stale scoring import | `migration_source.py` pins the scoring assets and checks `_native.legacy_seals` under the stopped lock. Both format-6 fixtures use one independent streaming digest in `tests/fixtures/format6.py`. Tests distinguish rowid gaps from a changed admission order. |
| Three private `state.py` aliases and `Novelty.experimental_estimate` | Tests import `_entry_receipts`, `_rebuild_selection` and `_replay_check` from `checkpoint_reports.py`. The reporting fixtures use the real observer reader and size guard in `novelty.py`. |
| `profile_storage.capacity_control` and `evidence_store.copy_verified` | `test_migration_capacity.py` samples the real forecast through the next save. `test_storage_conversion.py` checks offline relocation, missing and truncated files. Repack and independent recovery still exercise supported copy operations. |

### Dependencies worth checking before deleting a runner

- `scripts/checkpoint_scale.py` and `scripts/evidence_pilot.py` now share
  `profile_report.table_pages`. Both read closed SQLite images with
  `mode=ro&immutable=1`. Index bytes belong to the owning table. Unavailable
  `dbstat` yields unknown totals. Only the pilot scans object counts and
  payload lengths and measures reusable pages. `storage_peak.py` still
  needs the pilot for the engine comparison.
- `scripts/profile_capture.py` calls `profile_report.storage_cut`. The separate
  `scripts/storage_cut.py` validates comparison inputs for `compare_storage`,
  `storage_study` and `storage_review`. Preserve full `profile-hip.py` capture,
  report, regroup, recovery and storage accounting.
- `storage_runtime.py` and `storage-runtime.sh` serve the protected operator.
  `verify_migrated_run.py` also depends on runtime and collection code.
  `pilot-storage.sh` still needs the comparison image target. Keep the
  four original drivers byte-identical in the installation checkout.
- `state.py` can select split recovery from an existing head even when the
  creation flag is false. `checkpoint_pages.archive` also serves retired
  checkpoints. `evidence_snapshots.save` and `restore` are standalone trials.
  `pair`, `open_installed`, `verify_imported`, `verify_baseline`, `inventory`
  and `recheck` protect installed copies.
- `evidence.reassess` calls `format6.validate` for an earlier verdict.
  `migration.Source` also represents current data. Preserve dependencies of
  the selected format, including historical evidence, after retiring a writer.
  Check Rust registrations, embedded SQL and wheel contents as well as imports.

## Phase 26 preparation

**Scope.** The operator approved two support decisions. Keep sharded
Parquet as the sole supported history payload and SQLite as the active
database, posting store and recovery image. The compact SQLite-only
history copies are disposable comparisons. Retire direct format-6 intake
from the current tree after confirmed recovery. Preserve historical
evidence, replay, scoring and current-to-current activation. No operational
data expires as a result of these decisions.

**Checkpoint builds.** The [installed evidence](results.md#generation-48-through-private-restart)
identifies generation 48 and its format-6 producer
[`18b930e4`](https://github.com/grugnog/oeis-learn/tree/18b930e41ef9556022f1a16e3e7dde026abc126b).
Keep the catalog, scoring assets, original state and the producing Git
revision. Reconstruct the original build from Git if needed. The operator
removed the requirement to test a format-6 restore. The direct import
reader remains in use for conversion and original evidence checks. Keep the `fde6f6ad` image, drivers, approved stage, installation
and original tree. The [directory exchange](quickstart.md#use-the-default-state-directory)
changes the two paths without rewriting old receipts. The [earlier audit and fixed-worker trial](convergence-recovery.md#workstation-state-and-next-action)
have different reader identities. Keep their original reports. The
automatic retry ran in a separate checkout at
[`5c8f0265`](https://github.com/grugnog/oeis-learn/tree/5c8f0265f6bc30efb1ae8725d62730c676fa4dd0).
That commit is also the tested control before this cleanup. Preserve the
matching Rust toolchain and guest, Cargo.lock, Python wheel and test and
storage dependencies from that revision. Reproduce a report with the
actual image or installed wheel that produced it. The later automatic
trials at `2e569726` and `4c062214` share the approved input. Keep their
[separate receipts](checkpoint-verification.md#workstation-evidence).

**Last use of checker calibration.** The [original launcher](https://github.com/grugnog/oeis-learn/blob/f4f81606c3346f859a1105b54da00c1038d4a702/scripts/check-storage-hip.sh)
ran at `f4f81606` with `--retire-loop-probes`, read-only source and
catalog, a private volume and the revision-matched CPU comparison image.
Its `review.zip` SHA-256 is
`5efd6611576e8a01d2f69e5120741ff8f784a715163172106f473b406510abe8`.
The recorded preflight matched the rehearsal. All eight arms completed
without failures. The 16,384 requested positions included 18,122 events
with related occurrences. Interruption, storage pressure, resume, both
copies and private rollback passed. The [count decision](convergence-migration.md#workstation-evidence-and-operator-choice)
selects four on this host. Keep one as the portable default and as the
engine control. There is no unfinished position to resume in that report.

The newer study and its resume validation remain reproducible with the
[pre-cleanup code](https://github.com/grugnog/oeis-learn/tree/5c8f0265f6bc30efb1ae8725d62730c676fa4dd0/scripts).
Use each workspace's own recorded revision. Preserve its original files
and never translate an old approval into a new one. The launch, ZIP and
resume code, calibration-only capacity callbacks, tests and CI invocation
can retire together. The independent rehearsal still exercises real
low-space refusal, interruption and fallback. The generic operator keeps
reserve checks, explicit checker selection and progress. Its protected
`observe_pins` argument and the package's optional checker counters are
tied to pinned inputs. Revisit both with T435 after the last importer use.
Real single and multiprocess preview coverage remains in
[test_evidence_ownership.py](../../tests/test_evidence_ownership.py).

| Remaining consumer | Last required use |
| --- | --- |
| `collect_migration.py`, `verify_migrated_run.py`, `checkpoint-series.sh`, `checkpoint_overlap.py`, `reviewed-audit.json`, the restart and migration drivers | The automatic saves, overlap, shutdown and normal restart passed. Keep the protected image, source, installed identity and audited history through the final use of the [optional loss exercise and stopped directory exchange](quickstart.md#use-the-default-state-directory). |
| `checkpoint_scale.py`, paired and range fixtures, recovery readers | T375/T394 and T441–T444. Resolve measured verification and rotation costs. Keep all data-driven readers for real packs and retained scoring assets. |
| `pilot-storage.sh`, `storage_workstation.py`, `storage_rehearsal.py`, `storage_peak.py`, `evidence_pilot.py`, installed and expanded controls | T035/T043/T127/T275. Preserve earlier 128 × 2 evidence, matched 128 × 8 **one-checker** import, pressure, independent restore, continuation and operation comparisons through T447. The count study cannot settle this comparison. |
| Rate, live, variety and offline analysis tools | T022/T274, T058/T081/T116 and the reporting and analysis choices. See the [command inventory](#retirement-order-for-study-commands). Retain the detailed profiler and operator diagnostics. |

### Checks before removing more code

The 100 pre-removal cases passed on the installed `5c8f0265` wheel,
including checker archive validation, interruption, storage pressure,
the launcher, relocation and overlap. All 20 focused post-removal
cases passed, including the independent checkpoint measurement and
the real one- and two-checker previews. The controls in T275 still use
the same sample capture, engine comparison and recovery procedure.

Two installed release wheels exercised a disposable format-6 source
outside the producer checkout. `62f68810` wrote the old Parquet
installation at 128 × 8. A new process on `5c8f0265` refused the old
approval with unchanged source, stage and destination inventories.
After copying the installation and moving those three paths offline,
the new reader reproduced five ordered events, four replay results,
the generation-1 model score and entry report. One optimizer update
produced generation 2. It reopened at the new version. Temporarily
withholding a shard of each copy in turn recovered the other generation.
The original inventories, score and replay still matched after restoration.
This verifies the reader boundary on a small fixture. It does not test
workstation-scale fallback.

The migration drivers in the Dockerfile and build context match
`fde6f6ad`. The package, native inputs, installation pins, audit receipt
and three-save scripts match `5c8f0265`. The earlier full-audit and
fixed-worker reports passed the current reader checks. The installed
guest, CLI, monitor, profiler, migration and checkpoint help and shell
syntax checks passed. There is no remaining executable reference to
the removed calibration modules.

| Independent check | Evidence on the retained path |
| --- | --- |
| T428, capacity | Pinned the 128 × 8 layout in CLI and split-device forecasts. Recorded real allocation through a first save for two term lengths on both the default and selected paths. A layout mismatch keeps the forecast unknown. |
| T430 and T441, compatibility and recovery | The cross-wheel check above complements interruption, stale layout and approval, rollback ownership, damaged copies, reader pins, recovery, historical scoring and exact replay cases. |
| T437, admission | Malformed trial markers and missing columns must leave the receipt identities and schema untouched. Existing tests cover changed deliveries, retries, revoked support, parked work, recipient isolation and new and migrated updates. |
| T445, profiling | Kept recovery and regroup, pressure, deadlines, sampling and attribution coverage. Verified repeated requests, ordering and per-operation reads on the Parquet result independently of the SQLite comparison. |
| T451, variety | Checked the exact prior generation's score after opt-in, restart and rollback. Checked corrupt receipts, estimate labels and matched draw, credit and learner behavior. |

**T521 local validation.** The code at `6a0379b4` used the installed
`5c8f0265` wheel with identical package and native inputs. The locked Rust
workspace passed 136 tests and the PyO3 suite passed 28. All 2,021
distinct CPU Python cases passed. The parallel group passed 1,920,
isolated transport 52, serial 47, offline AMD compilation one and the
CPU interpreter five. Four cases ran in both transport and serial.
This includes the restart test with 8,193 suspended jobs. Offline
compilation emitted the existing Triton floating-point fusion warning.

The paused-owner watchdog missed its child join deadline during an
initial run alongside migration tests. It passed in isolation and in
the full serial suite. CI now schedules that test on the serial runner
without changing the watchdog or its assertion. These checks do not
establish workstation performance or authorize the remaining retirements.

### Review after the third automatic trial

All 161 focused CPU cases passed on the `f6427e96` installed wheel.
The package and native sources match the `4c062214` workstation build.
The run covered storage boundaries, independent relocated shards and
rollback copies, repack refusal, device pressure, forecasting, overlapping
verification and the private restart controller. The four protected
migration drivers still match `fde6f6ad` byte for byte.

The [release review](results.md#release-review-after-phase-34) left
T426 open at that time. The [post-exchange decision](results.md#post-exchange-cleanup)
resolved code retirement separately from performance acceptance. The
unselected backup experiment and the supported historical page archive
shared code. The historical reader remains necessary.

## Conditions for Phase 26

These were the original gates for system removals. The operator’s
revised scope and the disposition of each component are [above](#retired-and-retained-components).
Use the [existing decision record](local-recovery.md) and the
[measurement contract](contracts/measurement.md). Record evidence links,
producer and reader revisions, owners and decisions in the existing results
and release records. No second approval format or permanent compatibility
registry is needed.

1. **Installed and working.** Reconcile the one protected preparation,
   all blockers, ordered export, original and new membership, retained
   versions, learner and mandatory work, actual hours, capacity and reserve.
   Require separate operator approval for installation. Confirm cold restore,
   continued discovery and applied learning, a subsequent ordinary checkpoint,
   fresh restart, independent fallback, relocation and preservation of the source. Use the
   [external review](migration-review.md) and the [authorized private
   exercise](first-restart.md) for what they actually check. The exercise
   omits the rollback tree. Its success cannot establish production peak,
   mature throughput, sustained growth or rollback.
2. **Select before deleting.** Keep the exact comparison code until the
   relevant decisions in T022, T035, T043, T058, T081, T082, T116, T127 and
   T274–T276 are recorded. Retain the 128 × 2 reproducer and the distinct
   128 × 8 matched comparison, pinned importer, indexed SQLite control,
   analytical reader, live and recovery controls through their last required
   use. Preserve the one-checker matched control and the independently
   selected workstation count. Follow the existing escalation rule on any
   miss or missing evidence. No result is promoted by a deletion.
3. **Inventory before retiring readers.** Account for every supported save,
   open stage, backup, history epoch, report, independent copy and rollback
   tool. Distinguish disposable fixtures from real data. If an old layout
   has a real consumer, keep the minimum required reader until a tested
   transition or verified archive access meets its support obligation.
   Unknown provenance blocks that removal. Never silently reopen an
   unsupported layout as a new database.
4. **Retire then recheck.** Freeze reproducible controls at an immutable
   revision with dependencies, command, geometry and private input identity.
   Retain prior raw records, failed observations and limits. Test the
   surviving build against independent expected results. T083, T175, T352
   and T397 describe work completed by this phase. Close those tasks
   once the associated removals and verification pass. Use the decision
   portion of T116 before retiring its variants and close it after rechecking.

### Intended final support

- With sharded Parquet accepted, use one physical historical payload writer.
  Make the generic CLI, direct API, operator, estimates, resume and approval
  validation agree. Reject obsolete explicit settings and wrong seals
  without mutating the destination.
- Use the pinned, tested build for one-time import reproduction once
  recovery and final comparisons are complete. Keep the migration
  command for ongoing maintenance, the original producing reader, exact
  verification, scored generations and rollback. Never infer that a
  pinned importer can substitute for reading a current save.
- Keep one production implementation of each selected function. Retain
  normal CPU and GPU operation, the three decoders, monitoring, detailed
  profiling, operator controls and [retention obligations](contracts/retention.md).
  Distinguish a supported reporting policy or real recovery state from an
  experimental factory. Delete switches that can only select rejected code.
- Reuse qualified measurements with matching inputs. Run affected CPU checks
  on clean installed packages, keep timing isolated, and identify the minimum
  outstanding workstation evidence for the operator. Never schedule a new
  full migration, training run or HIP study just to retire a script.

## Retirement order for study commands

Keep live commands usable until retirement. Record the final usable revision
of each group, then delete its dispatch, options, exclusive imports, fixtures,
driver lists, packaging and docs together. Where a surviving operation uses the
same helper, move its caller first. Delete the module when its last use ends.

| Consumer in `scripts/profile_storage.py` or the launcher | Last use and action |
| --- | --- |
| `--evidence-stage`, `--resume-evidence`, `--evidence-pilot`, `--installed-pilot` and `--long-positions` | Phase 25 only narrows standalone layouts. Once T035/T043/T127/T275 and the related recovery controls finish, retire both pilot modes with the selected historical reproducer pinned. `evidence_pilot.py` and `storage_peak.py` both call `migration._convert`. |
| `--evidence-queries` | `check_evidence_queries` launches `python -m scripts.evidence_queries` in an isolated process. Remove dispatch and optional dependencies together after the offline decision. Keep PyArrow in the selected storage environment. |
| `--format6-inventory`, `--checked-layouts`, `--stopped-databases`, `--migration-forecast` and the pilot rehearsal | Retire sampling and old case projections after the last source review. Trace the remaining read-only accounting, observed growth and forecast commands separately. Remove duplicate wrappers around a supported operation. |
| `--growth-cut`, `--growth-from` and `--database` | Keep the supported capacity and interval diagnostics. Check the [matched forecast procedure](forecasts.md) and retained profiler consumers before eliminating redundant inspection commands. |
| `--live-trial`, `--retention-trial`, `--range-trial` and `--variety-trial` | Once the corresponding live, retention, recovery or reporting choice is recorded, retire the fixture builders and switches with the experiments. Keep selected runtime behavior and failure tests. |
| `--rate-calibration`, `--matrix`, `--trace-groups` and `--throughput` | Keep the controls and default paced or burst pilot for T022/T274 and the matched release decision. Then retain only the measurement interface still required by T175. Preserve reference records and reproduce retired experiments at their pinned build. |
| Guarded launch, migration review and first restart | Keep the exact original driver through retry and approved apply. Keep probe decisions bound to real reviewed inputs. Verify source preservation and supported maintenance before retiring any one-time operator tool. |

T427 must confirm the [approved scope](#phase-26-preparation) against
the remaining inventory before each retirement. A newly discovered real
consumer or unidentified stage keeps its reader until reconciled.
Preserve the working installation and its rollback path throughout.
