# Follow-up to the migration and recovery review

## What changed

The first two reviews and their measurements are in [convergence.md](convergence.md).
Phases 20 and 21 review the implementation at `6aeac76a`, with tasks collected
by `64398c07` and `a6d11d81`. Local validation covered `4e447838`
and the follow-up `7b9d48a5`. See the [test record](#validation).
[Phases 22 and 23](convergence-migration.md) supersede the operational
advice below. The checker calibration completed. The next operation is
private preparation with four requested checkers. Keep the original
format-6 save and its reader. Installation and training remain separate.
The following tables describe the earlier review and measurements.

## Source, queues and reactivation

| Tasks | Finding and resolution |
| --- | --- |
| T298 | A withdrawn winner could erase the memory of first success. A sealed lifetime table combines earlier first markers, learning membership and representative facts. A later qualifying activation can earn current credit without a second lifetime first. The test covers a former loser, loss of the last winner, two activations and rediscovery. |
| T304, T351 | The previous ZIP recorded **107** probes without enough evidence to classify them individually. Require the ordered training snapshot and all loop winners, including a replacement in slot zero. Reject missing or duplicate witnesses, invalid ranks and missing pools under the sampler policy. Generation-scoped errors cover SQL NULL and malformed summaries. A mixed fixture verified default refusal, explicit retirement, resume, install, submission of the mandatory fast job, one learner update, save, reopen and the original ordered pool in rollback. The real counts, decision and ordered digest are still due. **Later review.** The later census separated all 107 waiting and zero dispatched. A simulated decision gives no real authority. Policy and winner witnesses now include target, shared prompt, origin, held count and initial band. |
| T306 | Reject pending switches, aliases, indirect dependencies, replaced locks, unexpected sidecars and changed assets at immutable opens and handoffs. Recheck the original archive, optional history, mailbox and stage before publication. A clean wrapper invocation alone is insufficient. |
| T307 | Reconstruct each available generation's membership, first-solution bands, held-out totals, qualification histograms and matching and extension sets in producer order. Reconcile the ordered winners using the producer's tie rule. Reconstructing a counter does not recreate an old training seal. The head binds the actual checkpoint. Earlier seal fields can have syntax checks only. Partial exports have explicit coverage. |
| T308 | Keep fast and solver requests in their queue order. Carry completed visible, admission and cross-target jobs to admission in order with their subset, retry information, reservation and origin. Verify the frozen executable including its old fuel rules. For a cross-target audit the subset belongs to the recipient. The source job's original subset may be unavailable. The format-6 producer did not persist every proposing model version. Mark unknown versions on the individual proposal or historical occurrence and use the head version only for compatibility. Do not fabricate a fit seed, source subset or held-out observations. Preflight checks pending intents without dispatch. |
| T309, T310 | The original epoch is the chronology of record. Mark derived activation links, distinguish proposal generation, recipient membership, withdrawal and unknown decision time, and give each comparison one owner. An unknown stored generation uses zero only as a sentinel. Compare stable selected donor audits separately from bindings and credit. Expose supplier turnover even when credit is unchanged. Unknown suppliers are explicit. Repeated activations must preserve cardinalities. **Later review.** Earlier supplier reporting used first membership. Use the selected winning audit for replacements and report an unavailable supplier as unknown. |
| T343 | A host-specific path could drop all visible state inside a guest. If the revision matches, the direct CLI authenticates the supplied catalog against the original prompts. Memoize per-entry checks and report the predecessor basis. Explicit mismatches fail. For changed revisions supply the preceding catalog. A near miss without evidence of its saved split still cannot authorize reusing a score. Review the dropped counts. |

The checks use `test_migration_probes.py`, `test_migration_cut.py`,
`test_migration_publication.py`, `test_storage_conversion.py` and
`test_integrity_convergence.py`. They include a source-end versus cap swap
that preserves the head totals. The additional generation projection may
make preflight slower. The next run measures that cost.

## Publication and space

| Tasks | Finding and resolution |
| --- | --- |
| T299–T301 | Carry an authenticated file inventory through the cold child. Recheck the protected trees, reviewed stage, four catalog inputs, mailbox and expected absences under the final locks. Both kinds of retry check the generation watermark and marker. Recover missing disposable work from the sealed image. Same-size replacements and a lost later marker fail before publishing or acknowledging the install. |
| T302, T317 | A reserved name did not prove ownership. Bind private directories and files to the input, writer, role and inode. Probe user extended attributes and hard links on private scratch. An interruption can leave a sealed stage and authenticated scratch. Revalidate under lock before removing only the owned remainder. Count actual remaining allocation. Ambiguous aliases, unclaimed old scratch or foreign files require inspection. Installed copies do not depend on private extended attributes. |
| T305, T314, T336, T349, T350 | Sync new directory entries through their parents. Plain and guarded preflight both check layout, history, queues, inodes and margin before issuing pins. Bind the request, build, inputs, retirement choice and reserve. Accept either order of the fresh wrapper flags. Require a matching direct CLI choice through apply. Keep the prior census and bounded failure history. An unrelated review must survive error reporting. |
| T311–T313 | Independently seal both review orders, guard and invalidation triggers, the typed exact-key transition across all periods and the continuation ledger. Validate the original generation-one set separately from later exact insertions. Recheck recipient and allowance data, cursors, gaps, outstanding schedules and visible FIFO bytes even when a substitution preserves all lengths. A failed save keeps the previous generation usable. A genuine pre-guard save can reprove its order. Removing a required guard cannot invoke that fallback. |
| T315–T316 | After learner fallback, repair only an owned alternate from verified independent bytes. A durable transaction records the pack, index, parents and manifest. Resume from those dependencies if the available base set changes. Publish the manifest last, verify against the original bytes, then protect all scoring files and markers through retirement. |
| T318, T321, T339, T347 | Use one typed inventory with distinct permissions for diagnosis, costing, install, retirement and portable export. Count by physical device and inode. Keep unknown and deferred bytes visible. Budget destination and scratch before expansion. Check sealed retired packs by their bytes, indexes, parent chain and markers. Six generations with four retired packs needed zero old SQL materializations for ordinary inventory and four for deep verification. Keep full recovery checks on the live pair and uncertified history. |
| T319–T320, T322, T344 | An omitted layout now prices staged compact SQLite. The workstation selects Parquet explicitly. Sum simultaneous work by physical device, including image, sort, checkpoint spool, installed data, reviewed stage and the next save. Protect the largest observed indivisible write and keep reserve floors across retries. Use the limiting device for each scenario. Changing inputs, committed work mix or space can invalidate a forecast. A reduced margin cannot leave an old training fit intact. |
| T337, T353 | Expiry uses authenticated ownership through quarantine, retry and unlink. Keep ambiguous buckets for operator review. A backlog of 29 expired files drained in bounded batches within the same UTC hour with collection disabled. |
| T338 | Validate an immutable operation before opening inputs. Distinguish estimate, preview, interrupted resume, inspection and installation. The expanded comparison oracle is private and cannot create staged approvals. Retain independent verification on every new trust boundary. |

The old free-space samples and estimates are **expired**. At fresh restore
on one volume the projected stage and installed files coexist with two
work images, one sort image and one Python spool image. Reserve is
additional. The size of the future image remains uncertain, including
data skew and the new packed ranks. The exact-margin test charges real
fixture allocations as preparation and apply proceed. It exercises the
guard arithmetic on a small fixture, without establishing a real upper
bound. Check the actual through-save and maintenance margins separately.
See the [recalculated sensitivity](capacity.md#phase-21--revised-single-volume-sensitivity)
for the cost of this correction. The earlier proportional **30–32 hours** has no measured upper bound.
It is neither the checker study duration nor a promise for a full import.

Fault injection and boundaries are covered in `test_installed_evidence.py`,
`test_evidence_ownership.py`, `test_migrate_storage.py`,
`test_rotation_convergence.py`, `test_paired_recovery.py`,
`test_migration_capacity.py`, `test_storage_forecast.py` and
`test_attempt_samples.py`.

## Cost and verification evidence

Treat the following as local structural measurements. They do not
measure sustained training throughput, private peak or a release gate.
The tests exercise both compact layouts where the distinction matters.

| Tasks | Result and interpretation |
| --- | --- |
| T303 | Instrumentation from list and status command entry, including an empty filter and a one-row limit, observed zero unrelated WASM or offer expansions with a certified projection. The reader still authenticates the image, training inputs, membership and evidence identities. An unsealed image requires full verification. Corruption still falls back. Earlier inner-query timings excluded this opening cost. **Later review.** Earlier metadata still hashed external files. T376 and T391 avoid that on certified SQL-only reads. Status cannot diagnose all external damage. |
| T323 | Use one indexed cursor per entry and allow a single temporary ordering step. A Python SQLite 3.53.1 progress hook on the same database measured 17,662 to 6,788 VM steps at 205 interleaved rows and 61,099 to 13,558 at 410. The native plan used one indexed scan. No permanent index was needed. |
| T324–T325 | Fifteen proposals for two entries needed 28 two-key comparisons. Losing withdrawals skipped winner decoding. Ten successive winner withdrawals required one family reselection and a transaction-local ordered queue. Four draws over two recipients with 258 earlier revoked or imported proposals used two grouped supplier statements and four proof decodes. A revocation after sampling failed authorization. Rechecking did not consume replacement RNG draws. |
| T326 | Page supplier identities and decode only the current owner. Keep full comparison decisions once and reference them for sibling recipients. Replay uses an ordered SQLite spill and a bounded decode window, including one oversized record when necessary. All originals remain checked. A caller explicitly requesting the full comparison list still materializes it. |
| T327, T346 | Removed the preliminary full target SQL restore. Inspect the sealed scratch database read-only, verify independent reconstruction, then copy once after final indexing. Use source and catalog receipts only within the authenticated cut. Changed identities or a new process force revalidation. An approved, unchanged format-6 apply can reuse the completed logical checks. Native admission order and qualification order remain distinct. Pass explicit scratch to the checkpoint spool. Replace view counts with checked base cardinalities and explicit ownership checks. **Later review.** The statistics cursor remains. T371 removes residual joined counts. T396 shares verified stage hashes within one cut while keeping distinct database and cold-process checks. |
| T328 | Bound typed native template transfers at 8,192 rows and 8 MiB per range, preserve the original period, key type and generation and reverify any resumed prefix. A test with 8,197 retained keys plus a later one used two nonempty pages. Also cover signed minimum period IDs, Unicode, NUL, BLOB and both SQLite table forms. Fold logical byte counting into the earlier native scan. |
| T330 | Check compressed checkpoint framing, expanded block bytes, individual object and guest limits and cumulative lineage before retaining data. Charge serialized requests, transport and replies to the bounded worker queue. A 256 MiB queue credit does not bound process RSS or Arrow/native memory. An excessive record or canceled child leaves the committed prefix for inspection. |
| T331, T345 | Retain one full integrity scan of the new immutable backup. Reuse verified hashes only on identical pinned paths and file stamps. A five-shard Parquet fixture read five shards on cold opening and five on creating the peer. The next three saves read zero unchanged shard or fallback SQL image bytes for hashing. A same-size replacement with restored mtime forced a digest and refusal. Full audits and cold restores retain independent checks. Eight proposals sharing code expanded at most one identical module and checked every offer. **Later review.** Zero external rehashes can coexist with a full integrity and foreign-key check, imported SQL verification, membership reconstruction and training seal. T375 and T394 measure those remaining costs separately. |
| T348 | Compute both review modes with a shared ranking pass and store up to 128 ordinals per indexed block. A 64-row page with lookahead seeks at most two blocks. A covering index would still require interleaving. Lazy construction would move sorting to the first review. An 8,193-event oracle verifies every ordinal in both modes. |

### Verification passes

T327 used both layouts with a five-event archive, one event per group
and one group per commit. Instrumenting `evidence_store._verify` and
`Publisher.verify` counted the following calls separately. The empty
initial scan has zero events. Both layouts had identical counts.

| Operation | Nonempty evidence chains | Publisher checks |
| --- | --- | --- |
| Resume after one commit | One prefix of 1 and one independently reconstructed chain of 5 | 2, scratch cut and indexed stage |
| Apply | One stage chain of 5 | 2 in the parent and 2 in the independent child |
| Completed retry | One installed chain of 5 | 1 restored image |
| Reactivate | One source chain and one newly published chain of 5 each | 1 restored head and 2 destination checks |

The restored head's inventory formerly triggered another complete SQL
verification on reactivation. The repeat now checks the identical
certified marker and file contents. A second open still verifies
independently. The child checks both its cold image and the actual
initialized state immediately before dispatch. Reconstructing activation
inputs, hashing physical files and packet-level checks have separate
costs from these call counts.

### Corrections to the review

- **T346 was partly a false positive.** A second physical copy of all
  evidence shards at stage sealing was inferred from the code. Sealing
  renames the work directory. A separate independent scratch copy is
  intentional until sealing for interruption recovery. The duplicate
  SQL image restore and several repeated scans were real. Cache catalog
  pins only while every dependency stays pinned. A digest of inventory
  alone cannot detect a changed external b-file.
- **T345 and T347 need a trust boundary.** Reusing a verified fallback
  or a certified retired pack is safe only with unchanged ownership,
  content evidence and parent links. The current mutable writer still
  pays for an independent backup. Full verification stays available.
- **T343 has a narrower guarantee than all parents surviving.** Equal
  catalog revisions resolve inaccessible host paths. They cannot prove
  the exact old visible split if a historical score has no signed prompt.
- **T352 is explicitly post-acceptance.** Keep isolated controls needed
  for T082, T116 and T175, earlier readers and the rejected-result
  reproducers. No experimental writer has been selected by these fixes.

### Local measurements

T348 used a synthetic 40,100-event SQL comparison with 107 entries.
These are rank-table costs only. The independent ordered output agreed.

| Reusable occurrences | Original rows | Packed blocks | Original bytes | Packed bytes |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 80,200 | 628 | 1,044,480 | 376,832 |
| 39,618 | 40,582 | 318 | 528,384 | 188,416 |

This is about 64% less rank storage in both cases. The change in
30-million-event sort spill and whole-image size remains unmeasured.

T329 compared a one-checker serialization control against canonical
request, decision and publication slices using the same provenance and
native build. The instrumentation counted Python encode calls and
returned bytes during preview. Both layouts preserved the ordered
history and donor digests, including after apply and stopped reopen.
Arrows below show control to candidate. The Python traced peak excludes
native, Arrow and child allocations.

| Fixture | Layout | Events | Donor reads | Encode calls | Encoded bytes | Traced peak bytes |
|---|---|---:|---:|---:|---:|---:|
| unique | sqlite | 16 | 15 | 814 → 845 | 1,296,096 → 1,169,140 | 5,409,941 → 6,291,387 |
| unique | parquet | 16 | 15 | 997 → 1,028 | 1,394,197 → 1,231,161 | 5,409,153 → 5,409,153 |
| long | sqlite | 5 | 4 | 275 → 284 | 4,949,787 → 4,915,709 | 5,409,370 → 5,409,370 |
| long | parquet | 5 | 4 | 326 → 335 | 4,976,161 → 4,932,693 | 5,409,337 → 5,409,337 |
| repeated | sqlite | 128 | 128 | 6,427 → 6,683 | 75,983,664 → 74,864,120 | 40,001,731 → 40,001,188 |
| repeated | parquet | 128 | 128 | 7,836 → 8,092 | 76,828,324 → 75,419,028 | 38,604,970 → 38,604,612 |

The fixtures used 16 distinct attempts with eleven new assignments,
five events at 10,001 input terms and 128 repeated events. Smaller
slices added encode calls and the small unique SQLite case had a higher
Python peak. Encoded bytes fell in all six comparisons. Preserve those
trade-offs. This alone cannot justify a throughput claim.

T340 measured three successor rotations after the first additional save
of a five-event migrated fixture. Each save adds one fit and one
no-assignment admission with unchanged learner state. Values are local
debug measurements. Changed bytes compare corresponding 4 KiB pages.
Counts are native WASM, offer and proof decodes followed by expanded
bytes. The last six columns are milliseconds.

| layout | gen | recopied bytes | changed bytes | native counts | backup | verify new | verify fallback | archive | verify pack | retire |
|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|
| sqlite | 2 | 331776 | 233472 | 20/10/12/25766 | 36.5 | 68.6 | 4.8 | 0 | 0 | 0 |
| sqlite | 3 | 405504 | 159744 | 22/12/12/29268 | 34.3 | 59.5 | 3.6 | 36.3 | 1.8 | 3.4 |
| sqlite | 4 | 409600 | 155648 | 22/14/12/32224 | 19.4 | 72.4 | 3.8 | 34.0 | 3.0 | 3.8 |
| sqlite | 5 | 409600 | 155648 | 22/16/12/35184 | 16.2 | 71.9 | 3.4 | 27.6 | 2.0 | 5.6 |
| parquet | 2 | 323584 | 229376 | 20/10/12/25766 | 21.1 | 224.9 | 12.0 | 0 | 0 | 0 |
| parquet | 3 | 393216 | 163840 | 22/12/12/29268 | 39.8 | 133.5 | 7.1 | 54.6 | 2.3 | 3.4 |
| parquet | 4 | 401408 | 155648 | 22/14/12/32224 | 36.5 | 108.3 | 6.7 | 49.2 | 3.2 | 6.2 |
| parquet | 5 | 401408 | 155648 | 22/16/12/35184 | 51.6 | 118.2 | 6.2 | 40.3 | 3.0 | 13.7 |

By generation five both layouts recopied about 72% unchanged SQL bytes.
The peer reused 29,294 Parquet bytes after its first copy. Both repacks
rewrote two active images and replayed five checks. Repack and portable
replay took 622.5 and 410.5 ms for SQLite, 911.4 and 461.3 ms for the
hybrid. A prototype with smaller mutable state and separately sealed
history is worth testing after the recovery decision. Keep standalone
backups and serial rotation now. This experiment cannot decide SC-006.

## Review evidence

- T332. The empty baseline must use real files and matching build,
  geometry and inode evidence. Reject duplicate assets and inadequate
  reserves. Independent files with identical content are valid.
- T333–T334. A digest alone does not establish a result. Validate typed
  pairs, equal work, positive denominators and per-stratum decisions
  including both orders. A positive decision also requires an explicit
  review of those raw inputs. Bind installation, cold recovery, order
  and rollback to the exact installed cut, engine, geometry, replicas,
  decisions, catalog, builds and complete nonoverlapping clock record.
  The [measurement contract](contracts/measurement.md) lists fields.
- T335. Checked the actual full-receipt policy with diagnostic collection
  off, default, changed, full, expired, absent and inaccessible, plus
  the binary control and isolated terminal variant. The nine fixtures
  check delivery conflicts, counters, next update and portable recovery
  without the source or diagnostic files. The old 753-byte reduction
  saved no allocated page. Keep full receipts. FR-020 requires an
  operator disposition before any change.

## Remaining decisions

| Tasks | Evidence still required |
| --- | --- |
| T304 | [Census complete](convergence-migration.md#workstation-evidence-and-operator-choice). Running the guarded command authorizes optional retirement for that new continuation alone. |
| T022, T058, T081, T116, T274 | [Calibration and comparison reports](validation.md) for the respective actual CPU and HIP builds. Preserve prior failed and inconclusive pairs. Require fresh and mature runs, both orders, equal work and the [declared limits](contracts/measurement.md) on the chosen combined build. The checker study does not calibrate training. |
| T035, T043, T127, T275 | [Direct migration evidence](import.md) on matched 401,000-event and diverse held-out cuts for the selected geometry, indexed SQLite and pinned importer. Include actual CPU, replica bytes, peak, next save, scheduled mature reads and continuation. Keep the two-group reproducer separate. The short study cannot replace a matched trial. |
| T082, T276 | Review [operator evidence](quickstart.md#later-operator-decisions) on the actual volume and exact build, including blockers and reserve. Authorize inactive preparation separately. Use that one reviewed stage for a single authorized installation. Verify full ordered export, physical peak, adjusted ratio, first cold recovery, rollback, continuation and next save. No deployment follows automatically. |
| T083, T116, T175, T352 | After acceptance, finish the [release record](contracts/measurement.md), supported operating guide and disposal checklist. Remove rejected live admission and split-backup hooks, consolidate redundant probes and preserve isolated negative-result evidence and supported rollback readers. |

## Validation

The local CPU checks used Python 3.12, the locked Rust dependencies and
installed release builds. On `4e447838` the four storage probes, 26
PyO3 library tests, 136 Rust workspace tests, independent installed
guest and CLI checks passed. On a 640-event stopped fixture the CPU
container exercised preflight, guarded preparation, sealed retry and
two applications of the same digest. The retained archive was identical
to the source, byte for byte.

The follow-up build `7b9d48a5` binds the verified digest to the native
handoff, distinguishes a changed guest from an oversized one and
reuses the authenticated head during reactivation. The repack test
authenticates each proof against its own publication before logical
comparison. Two old test assumptions needed further changes.

- Preserve the unknown proposing-version marker in the independently
  reconstructed pending job. Six continuation tests passed, including
  the deliberately perturbed source on both layouts.
- Bind the page of ranks in the SQL plan test and also check the
  indexed two-block seek. Both direct install, repack, fallback and
  learning cases passed on the revised build.

A separate synthetic preview with 5,173 events produced six commits.
The reader and independent control agreed, and the interior counter
included exactly 4,096 events after excluding the first 1,024 and
last 53. These checks ran alongside other tests. No shared-host rate
from this validation was used to select a worker count.

The rebuilt wheel passed 36 focused checks including boundary-space
accounting, migration, queue dispatch and provenance, both launchers,
probe handling, native pins, repacking and recovery. It repeated the
640-event operator run successfully. In a network-disabled CPU
container with read-only inputs, the new checker driver exercised
fresh and resumed invocations against a synthetic 2,048-event stopped
publication. All eight positions matched the independent control on
391 selected events, followed by both installed readers, continuation,
space pressure, interruption, both recovery slots and rollback. A
one-shard sample correctly left its interior rate unavailable. This
used Docker locally. The workstation launcher uses Podman. No real
format-6 state, workstation timing or accelerator was involved.

The full CPU matrix started with the first wheel. The serial group
passed 45 tests including the restart endurance case. The offline AMD
compile and five interpreter tests passed. The first four-worker run
had 1,682 passes and nine failures. The three fixes and four test
corrections above resolved seven of them. Two worker-transport cases
hit their 10- and 20-second limits with other validation processes
active. On the installed follow-up wheel the standalone guest passed,
all 52 worker-transport cases passed in isolation, and both affected
cases passed twice more on the same limits. This is consistent with
host contention. No worker deadline or scheduling policy changed.

A final four-worker run on the installed `7b9d48a5` wheel passed all
336 tests across `test_migration*.py`, `test_migrate_storage.py`,
`test_storage_conversion.py`, `test_installed_evidence.py`,
`test_evidence_continuation.py`, [archived checker tests](https://github.com/grugnog/oeis-learn/blob/5c8f0265f6bc30efb1ae8725d62730c676fa4dd0/tests/test_storage_checkers.py) and the
integrity and rotation convergence suites. All nine failures from the
initial run passed on retest. This targeted rerun covered the affected
groups. The entire matrix was not repeated. These counts overlap.

The migration and checker launchers passed `bash -n`. Formatting
checks passed for all changed Rust files. Repository-wide `cargo fmt
--all -- --check` still reports differences in six unchanged files.
