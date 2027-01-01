# Storage cleanup decisions

> **Current decision.** Installation and first private restart at `fde6f6ad`
> are complete. Keep both saves stopped. T503 needs [three private periodic
> saves with automatic sizing](checkpoint-costs.md#workstation-procedure).
> See [failure guidance](checkpoint-costs.md#diagnosing-a-stopped-trial),
> [evidence still needed](convergence-recovery.md#performance-decisions-and-dependencies)
> and the [PR fast-forward gate](convergence-recovery.md#branch-reconciliation).
> Keep PR #91 pinned pending workstation checkout and rollback checks.

[Phase 25](tasks.md#phase-25--cleanup-during-private-preparation) was completed on
`010-phase-24-local`. [Phase 26](tasks.md#phase-26--cleanup-after-verified-installation)
requires T426, explicit approval and the remaining comparison evidence. Both phases retire **code**. Neither grants permission to install,
change the selected run, discard data, prune an image, expire a backup or
delete a study directory.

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
| SQLite index and postings alongside immutable Parquet shards | Selected history, ordered reads, donor lookup, repack and independent recovery copies | Keep together if accepted. Test copied saves with no access to the original paths. |
| Compact SQLite **history payload** | Second installed layout, current generic migration default and matched control | Keep through selection. On a Parquet decision remove the alternate creator, SQL payload path, lookup branch and selectors. Account for real retained artifacts before deleting any required reader. |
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
were retired. One moved to the CPU fixtures. The [operation comparison](operation_probe.py)
remains in this directory until the installed comparison is settled.

| Retired path or entry point | Surviving owner and coverage |
| --- | --- |
| `probe.py`, `wasm_probe.py`, `step_probe.py`, `timing_probe.py` | [Original scripts, CSV and commands](research.md#isolating-one-repeated-field). The [estimator test](../../tests/test_storage_comparison.py) uses a fixed distribution with independently derived bounds for both orders. Real publication size and learning history remain covered. |
| `screen_probe.py` and `verification_probe.py` | [Cross-process reuse](live.md#visible-results-after-restart) and [whole-prefix validation](recovery.md#constant-new-work-with-growing-history) retain recipient isolation and first-step tampering after a full page. Checkpoint scaling remains needed for T375 and T394. |
| `read_probe.py` and its dynamic imports | [The shared fixture](../../tests/fixtures/storage_reads.py) owns the CLI and the tests. It compares ordered requests and answers, including deliberately cold reads. See the [read commands](quickstart.md#count-historical-reads-during-training). |
| Raw study arms in `evidence_store.py` and `scripts/profile_storage.py` | The disposable stage accepts SQLite and Parquet. Rejection of the old names precedes creation and resume. Packed indices, Parquet detail, current sharing and the independent expanded control remain. |
| `format6.validate_order`, `format6.audit_digest` and a stale scoring import | `migration_source.py` pins the scoring assets and checks `_native.legacy_seals` under the stopped lock. Both format-6 fixtures use one independent streaming digest in `tests/fixtures/format6.py`. Tests distinguish rowid gaps from a changed admission order. |
| Three private `state.py` aliases and `Novelty.experimental_estimate` | Tests import `_entry_receipts`, `_rebuild_selection` and `_replay_check` from `checkpoint_reports.py`. The reporting fixtures use the real observer reader and size guard in `novelty.py`. |
| `profile_storage.capacity_control` and `evidence_store.copy_verified` | `test_migration_capacity.py` samples the real forecast through the next save. `test_storage_conversion.py` checks offline relocation, missing and truncated files. Repack and independent recovery still exercise supported copy operations. |

### Dependencies worth checking before deleting a runner

- `scripts/checkpoint_scale.py` imports `_image_pages` from `scripts/evidence_pilot.py`.
  `storage_peak.py` and `storage_checkers.py` use the pilot too. Keep the
  needed measurements in one place until each consumer retires.
- `scripts/profile_capture.py` calls `profile_report.storage_cut`. The separate
  `scripts/storage_cut.py` validates comparison inputs for `compare_storage`,
  `storage_study` and `storage_review`. Preserve full `profile-hip.py` capture,
  report, regroup, recovery and storage accounting.
- `storage_runtime.py` and `storage-runtime.sh` serve the protected operator.
  `verify_migrated_run.py` also depends on runtime and collection code.
  `check-storage-hip.sh` and `pilot-storage.sh` are study launchers.
  The protected build can still need the same image target and driver files.
- `state.py` can select split recovery from an existing head even when the
  creation flag is false. `checkpoint_pages.archive` also serves retired
  checkpoints. `evidence_snapshots.save` and `restore` are standalone trials.
  `pair`, `open_installed`, `verify_imported`, `verify_baseline`, `inventory`
  and `recheck` protect installed copies.
- `evidence.reassess` calls `format6.validate` for an earlier verdict.
  `migration.Source` also represents current data. Preserve dependencies of
  the selected format, including historical evidence, after retiring a writer.
  Check Rust registrations, embedded SQL and wheel contents as well as imports.

## Conditions for Phase 26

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
   fresh restart, independent fallback, relocation and rollback. Use the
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
  without mutating the destination. If another format wins, document the
  decision and invert the relevant retirement list before work starts.
- Prefer a pinned, tested reproduction path for a completed one-time import
  if no further direct imports are required. Keep the migration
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
| Guarded launch, migration review and first restart | Keep the exact original driver through retry and approved apply. Keep probe decisions bound to real reviewed inputs. Rehearse rollback and supported maintenance before retiring any one-time operator tool. |

Record two explicit support decisions at T427. If all compact SQLite-only
artifacts are disposable and no outstanding stage relies on them, remove
both its history writer and reader. If another direct format-6 migration
will be needed from the current tree, retain the single verified importer.
Otherwise keep its tested, pinned build for reproduction and rollback.
Until those facts are established, keep the affected readers and commands
available. Neither decision affects Phase 25.
