# Storage cleanup decisions

[Phase 25](tasks.md#phase-25--cleanup-during-private-preparation) can proceed on
the isolated development branch. [Phase 26](tasks.md#phase-26--cleanup-after-verified-installation)
starts after the selected installation has worked through recovery and continued
learning. Both phases retire **code**. Neither grants permission to install,
change the selected run, discard data, prune an image, expire a backup or
delete a study directory.

## Phase 25 checks

Work started at `4c92ec3aa8e2d04f07cbd71b9f2da219fb477c67`. That revision
added only documentation to the `a562490a` wheel sources. The installed
package matched the tracked Python modules byte for byte. Before editing,
158 focused CPU checks passed. We retained one small independent
installation per candidate layout with the producer's approval, ordered
records, status, generation-one replay and source and stage inventories.
All inputs for these checks are synthetic.

## What depends on what

This inventory compares [the merged starting point](https://github.com/grugnog/oeis-learn/tree/14ddde5e363f8194d209e4d03cd57ccc47c42614)
with [the Phase 24 tree](https://github.com/grugnog/oeis-learn/tree/a562490ae4bcb89344449827537d7c71411de1c2)
across 217 changed files. It follows Python imports and call sites, Rust
bindings and SQL, script dispatch, tests, package inputs and documented
commands. Recheck the consumers at implementation time. A name search alone
misses PyO3 export names, CLI dispatch, subprocesses and file-based imports.

| Storage or operation | Present consumer | Intended disposition |
| --- | --- | --- |
| Original format-6 SQLite archive, lineage, learner and scoring assets | Stopped reader, validation of original facts, rollback to producer | Preserve source and independently usable producer. Separate one-time conversion from evidence still interpreted by current readers. |
| Fresh working database and compact active SQLite publication | Admission, queue, mutable training data, live additions, statistics, lookup and checkpoint restoration | Keep. A clean start and an imported start have different initial facts. Exercise both. |
| SQLite index and postings alongside immutable Parquet shards | Selected history, ordered reads, donor lookup, repack and independent recovery copies | Keep together if accepted. Test copied saves with no access to the original paths. |
| Compact SQLite **history payload** | Second installed layout, current generic migration default and matched control | Keep through selection. On a Parquet decision remove the alternate creator, SQL payload path, lookup branch and selectors. Account for real retained artifacts before deleting any required reader. |
| `inline` and `shared` standalone study layouts | Early [size controls](import.md), disposable `--evidence-stage` and a test matrix | Retire in Phase 25. Neither is an approved installation layout. Keep inline fields and shared objects that occur in real records. |
| Expanded conversion, standalone stores and backup trials | Independent control, recovery exercises, installed versus standalone probes | Keep isolated through their last open comparisons. Retire the creation and dispatch code together in Phase 26. Keep small independent expected results and failure cases. |
| Current-to-current activation, selective reads, historical inspection and scoring | Catalog or policy changes, existing history and new discoveries | Keep a single path for each operation. Current activation is also a consumer of the migration modules. |

The workstation is using [the pinned build](https://github.com/grugnog/oeis-learn/tree/fde6f6ad8bd738054c30583b9569f0b97e6d98dd).
It owns the protected paths, image, wheel, four drivers, retry and separately
approved apply. Even deleting one unused Python function can change build
identity. Keep the original checkout and records unchanged. A cleaned build
must reject a foreign approval before writing. It must still open supported
**installed** data independently of that approval. Never repin the stage to
make a test pass.

## Phase 25 boundaries

| Remove or simplify | Evidence and limits |
| --- | --- |
| Initial layout, WASM and learning-step probes, persistent screen prototype | Keep the commands, assumptions and results at an immutable Git revision. The screen cache was rejected. Keep live shared execution, result coverage and the cross-process test. |
| Historical timing CLI and verification microbenchmark | `test_storage_comparison.py` loads the timing script with `runpy`. Retain independent expectations for both orders and the bound. Preserve damage checks from the zero-baseline chain experiment. `checkpoint_scale.py` measures the real save and remains needed for T375/T394. |
| File-based dependency on `read_probe.py` | `test_storage_read_mix.py` imports the probe by module name. Keep one callable implementation and a short documented entry for the open read decision. `operation_probe.py` still needs the installed comparison helpers. Do not drop either investigation. |
| Dead reference functions, imports and test constructors | T289 replaced the Python order scan with `_native.legacy_seals` under the source lock. `audit_digest` is used to make a fixture. Three checkpoint internals are re-exported by `state.py`. `Novelty.experimental_estimate` builds an observer for tests, distinct from the approved transition. |
| Test machinery exposed as application code | `capacity_control` is used by the capacity regression. `copy_verified` exercises a standalone copy. Move unique proof into tests or an existing supported operation, then remove redundant implementations. Preserve the actual backup and relocation contract. |

The eight executable research files total 894 lines at the reviewed revision.
Keep one implementation of each supported operation. Do not move a complete old implementation
into tests, retain compatibility aliases, or replace small removals with a new
framework. Preserve independent oracles, tiny pre-change examples and measured
results. Give historical commands their actual revision and environment.
For a script retired now, the [last complete inventory](https://github.com/grugnog/oeis-learn/tree/a562490ae4bcb89344449827537d7c71411de1c2/specs/010-reduce-discovery-storage)
is a starting point. Use the producing revision when it differs.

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
