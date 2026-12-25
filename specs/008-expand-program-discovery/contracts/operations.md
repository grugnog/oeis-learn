# Contract — Activation, maintenance, related search and reporting

Proposed changes to `oeis-learn` and the existing launchers. These interfaces
are for implementation and validation. No new command ships with the plan.

## Upgrade and recovery

`oeis-learn migrate --state OLD --catalog PIN --destination NEW --preview`
reads a stopped format-6 save with its original policy and validates all
referenced assets without altering OLD. Report selected generation, model
receipt, historical counts, independently reusable proofs, extensions,
changed splits, pending work, quarantined rows, possible coverage loss,
training/donor impact and expected storage as an estimate. Return a digest
binding the preview to inputs, policy and operation. Do not run a sweep.

`oeis-learn migrate --state OLD --catalog PIN --destination NEW --apply DIGEST`
checks that preview and source still match, exclusively owns an empty or
compatible interrupted destination, and produces a new generation. Repeat
to resume. The importer must do the following.

1. Verify the old archive, catalog, evidence seals, model and recovery assets.
   Join every available clean event through verdict, selected and original
   binding, solver, prompt and rule records. Reconcile membership with
   alternatives and provenance. Count missing originals separately.
2. Require explicit v4 coverage receipts for active status. A recorded source
   end needs a matching complete authenticated source and split. A cap alone
   is insufficient. Invalidate stale training rows, sampled-but-uncommitted
   work, donor eligibility and affected derived indexes together. Do not
   remove independently valid alternatives or visible correction candidates.
3. Preserve the old checkpoint's weights, optimizer, RNG streams, data order,
   counters and every outstanding obligation. Convert in-flight legacy work
   into idempotent current requests or record an explicit recoverable blocker.
   Reconcile already published evidence without generating duplicate credit.
   Do not promise the same future search stream under new policies.
4. Validate a fresh-process restore, active roots, absence of unintended
   training and pending work coverage before marking NEW complete. Print a
   final reconciliation against preview. Keep OLD unchanged. On failure keep
   partial progress separate and resumable. Refuse incompatible destinations.

### Optional staged approval

Add `--stage PATH` on both preview and apply to use `migration/staged/v1`.
The existing `migration/v1` preview remains disposable. A staged preview
seals a closed database, projected prompts, converted checkpoint and summary
in a new private directory on the destination filesystem. Write the manifest
last and atomically expose the stage. The stage is inactive. Include its
size in the estimate. Bind the digest to the complete report, stage version
and location, file hashes, source receipt and assets, both catalog identities
and referenced originals, target configuration, destination and expected
restore results. Require a fresh path outside the inputs and installation.

Apply requires the operator's digest. Lock the stopped source, check all
pins, hashes, policy and blockers before loading staged content, and reuse
only a compatible stage. Check the partial or installed destination before
copying work. Reconcile an independent work copy before publication. Retain
rollback evidence, require a fresh-process restore and atomically install
under the destination lock. Preserve the sealed stage for retries. An
unsealed interruption requires a fresh preview. Never promote a disposable
preview by passing a staged path later.

Format-6 `--workers N` controls bounded read-only proof checking. Keep one
writer and require ordered results. Batch audit inserts before their links,
retain keys and constraints, and build the secondary history indexes before
review ordering in the same transaction. Emit throttled progress on stderr
unless `--no-progress` is selected. Exclude worker count, timing and progress
from the approval. Keep stdout to a single JSON report.

### Resume and rollback

Resume with the normal `run --state NEW --catalog PIN --device cpu|hip`.
Restore from the last durable save in one action. Pin one catalog per active
epoch. A later operator-directed catalog or policy activation uses the same
preview/apply boundary on a stopped generation. Recheck in-flight epoch IDs.
Never download a new snapshot implicitly. Roll back by stopping NEW, retaining
its evidence, then resuming OLD with the recorded producing revision, catalog
and settings. Never point the previous binary at NEW. Keep historical
`replay`, weights and evidence readable via pinned inputs and the appropriate
producing revision. Document that rollback cannot merge subsequent learning.

## Review service

| Interface | Semantics |
| --- | --- |
| `review preview --state S --catalog C --operation qualify\|simplify\|both` | Read-only impact report and scope digest. Show eligible, stale and unavailable counts, work and cursor. |
| `review start --state S --catalog C --operation OP --scope once\|follow` | Explicitly enroll one snapshot or keep following activated changes. Return review ID. A stopped save can run a finite review with local workers. During training submit to its publisher. |
| `review status\|pause\|resume\|cancel --state S --id ID` | Show applied and remaining work, age, limits, failures, last committed cursor and effective scope. Pause at a safe boundary. Cancel unscheduled work without deleting committed evidence. |
| `run … --maintenance off\|follow` | Default off for new runs. Persist explicit opt-in and operation across resumes. Off enqueues zero historical checks. Show effective setting on startup. |
| `--review-workers N` and `--review-bytes N` | Operator controls for concurrent background work and staging space. Apply backpressure and report waiting. Lowering limits must preserve cursors and outstanding identities. |

Use an exclusive publisher lock and durable control requests. Report requested
and effective states separately. An online command never opens a competing
evidence writer. Detect incompatible inputs before merging work. A disabled
or canceled review does not reactivate historical credit or cancel required
new-program checks. A re-simplification-only pass can propose replacements,
but a changed executable cannot enter current use without independent
qualification. Requalification-only preserves selection. In combined mode
simplify the recorded original under the new policy before qualifying.

Prioritize capped entries with longer authenticated files. Rotate across
entries, then alternatives, including expensive residuals. Use stable,
visible-only tie-breaks within an affected class. Identify stale sources by
digest, split, execution rules and policy. Apply unchanged coverage only on
proved compatibility. A superseding current result invalidates older leases.
Re-running unchanged review publishes zero new evidence or training credit.
Missing inputs leave specific records unresolved while unrelated work advances.

## Related-program CLI and live transfer

`oeis-learn related --state S --generation G --catalog C` accepts one of
`--entry Axxxxxx` or `--program FILE`, a positive `--limit K`,
`--mode structure|encoder|writer|combined`, `--group entry|program`,
`--format text|json` and an optional
`--target Axxxxxx` giving a prompt for program queries. A program file
contains a legal structure and optional validated assignment. Reject malformed
or conflicting inputs. Entry queries use the pinned visible prompt and, if
available, the entry's current structures. Program-only queries support
structure without an invented prompt. By default exclude the query entry
and exact self. Group by entry by default. Program grouping returns individual
program witnesses, including their entry and binding identities. No result count may affect qualification.

- Read one complete generation. Structure-only mode requires no accelerator
  or model. Score the encoder on visible sequences and the writer on legal
  candidate tokens with BOS/EOS handling, padding excluded and a declared
  normalization. Report mean raw log probability separately from any grammar-
  renormalized score. The latter must use the original legal masks.
- For saved-generation reference search compare all eligible distinct donor
  structures. Deduplicate exact structures while retaining all bindings.
  Reduce entry rank by its best scoring witness with deterministic ties.
  For combined ranking record available channels and contribution from each.
  Start with a sum of `1 / (1 + rank)` over available channels, ranks starting
  at one. Compare alternative scaling on exploration data only. Break ties by
  entry ID, structure bytes and binding ID. Pin versions, stable accumulation
  and evaluation mode. Report any approximate or restricted candidate pool.
- Return a versioned object with `query`, `generation`, `catalog`, `model`,
  `feature_policy`, `rank_policy`, `available_signals`, `omissions`, `scope`,
  `results` and `evidence` keyed by result identity. Each result includes rank,
  ID, structure, grounded form when available, constants, score components,
  matched updates and differing initialization, control, dependencies or
  return. Report ties, unavailable weights, unsolved targets and fewer than
  K distinct donors explicitly. No silent substitution for a requested
  missing mode. Attach evidence after ranking. Human output uses the same data.
- Live selection reads the same features with a bounded **proposal** shortlist,
  separate from universal recipient evaluation. Union structural, visible and
  current writer-derived candidates before learned scoring. Validate prompt,
  membership and model versions again at dispatch. Log opportunity, method,
  candidate and chosen witness, edit chain, assignment, model version and
  destination. Try actual refit and typed edits. A structural match does not
  permit a rewrite or skip a solve. Route every fitted result through the
  [same evaluator](evaluation.md).

## Training controls and compatibility

Keep `--auto-workers` and explicit fixed counts, the CPU reference, device
writer variants `compiled`, `rust-expanded-graph` and `triton-fused-graph`,
the paired rewrite test switch for full checks on misses and detailed `profile-hip`. Carry
settings through the launcher, checkpoint, status and profile receipts.
Version the proposal policy with bootstrap, mature rate, stateful share,
coordinated edit distribution, transfer allocation, eligibility definition,
maturity signal and seed streams. A resumed run uses the saved settings
unless explicitly migrated. Review changes to defaults before enabling them.

Retire `--cross-target-mode`, `--cross-target-matching`, their launcher
variables, restricted admission queues, legacy production readers and
experimental comparison switches at cutover. Give an actionable upgrade
message for incompatible saved settings. Keep origin and recipient attribution.
Update the README configuration table and smoke tests with the same release.

## Monitor and detailed profile

Extend progress JSON and `scripts/monitor-progress.py` together. Refresh
normally every minute. Display the snapshot, evidence epoch, current distinct
entries per inclusive band **20–99, 100–999, 1,000–9,999, 10,000–99,999,
100,000+**, signed changes and rates over the actual interval. Count an
entry once even with many bindings. Show pending checks, pairs checked this
interval and rate, earliest backlog age, completions, withdrawals, first
entries, alternatives, stale, unavailable, source-limited and exhausted work.
Keep partial and below-20 results in audit. Preserve historical totals with
their original band schema. Split intervals at policy or counter resets.
Do not present reclassification as discovery.

Report cumulative `rewrite_checks` separately for training and maintenance.
Split semantic errors from limit regressions, recoveries and joint exhaustion.
Include distinct participating rules, affected positions, windows and reuse.
The portable profile carries bounded work counters. The local comparison
export retains the bindings and first reproducer of each effect.

Normal counters cover bound arrivals, completed programs, distinct recipients,
coverage, exclusions, executions, reuse, queue pressure, maintenance service,
saves, proposal mix, explicit training offers, draws and successful consumption.
Detail only on request in `scripts/profile-hip.py` and its workload, capture,
report, recovery and review paths. Include distributions by group, strategy,
proof, cache level, retry tier and stop reason, service and queue times, memory
traffic where measurable, SQLite and IPC work, index build, spill, monitor cost,
model scoring and version refresh. Preserve existing GPU and system traces.
Keep raw hidden values out of progress and search logs. Represent unavailable
metrics as missing with a reason. Report counts, units, denominators and
clock scope. Check the normal path with profiling disabled.

## Current format and operator recovery

A fresh `run` starts universal evaluation, with maintenance off. An existing
current save retains its review selection. Run a stopped format-6 source
through migration first. Use the historical binary to resume it in place.
`--previous-catalog PATH` supplies a relocated predecessor for both preview
and apply. An unauthenticated prefix cannot support new coverage.

`run --drain` finishes recoverable work without requesting another proposal
page. Inspect pending work before activation. An explicit
`--retry-verification` retries suspended obligations after repair and
`--extra-fuel-tiers N` authorizes up to N additional fourfold steps (1–3).
Neither flag grants credit for an unresolved check. The source, signed
index, execution and coverage chain must still match.

Current listings expose qualified coverage, main-only and short-source
status and next-index observations. Use `--generation N` for saved models
and historical queries. The bit-ranking flags `--rank`, `--min-savings`
and `--min-ratio`, `score-model --checkpoint` and `restore-evidence`
belong to the format-6 producing revision. They are absent from the current CLI. Keep paired current checkpoints and shared immutable
ranges together when copying or restoring a state.

Verify the latest usable learner and work image together for training,
current status and profile capture. An explicit interval benchmark uses
the two authenticated work images alone. Retain the latest two verified
training pairs and the scoring model for each older generation. Share
unchanged learners across offline saves. Sync new directories and files
through the commit boundary before retiring a predecessor. Retain older
full bundles if an authenticated compact model cannot replace them.

A finite review pins the image digest, ancestry and enrollment watermark.
If that branch is unavailable, report the blocked generation. An exhausted
drain reports the outstanding fits and checkpoints them for later admission.
Distinguish leased work, runnable and suspended checks, pending visible
deliveries, logical execution storage and physical file footprint. Ages
on the durable work and delivery queues use publisher ticks. The profiler
also reports the count and compressed bytes of recipient pages read and
the number of per-slice recipient opens, including continuations.

### Learning during long comparisons

Ordinary training services deferred comparison slices even when historical
maintenance is off. Count unfinished audits separately from recipient checks.
Report distinct supporting verdicts first consumed by a successful optimizer
step separately from repeat consumption and first use of an entry. An offer
or draw alone establishes no training effect. Preserve the time ordering
of offers and uses across window boundaries. Retain older portable archives
with these observations absent. Background audits and ordinary qualification
share cancellation, recovery and actual storage-failure handling.

### Service counters

The monitor shows interval rates for admissions, retirements, completed
programs, parking and reactivation. The profile reports deltas per active
second. Commit the counters with their transitions, including cancellations
and replacements. Check both balances across compatible endpoints.

* Change in pending equals admitted less retired.
* Change in parked equals newly parked less reactivated and canceled
  parked items. An unsuccessful retry can cause both a reactivation and
  another parking event in one interval.

Inspect pending repairs, runnable owners, active reservations and durable
bytes separately. Preserve missing fields on earlier captures. A counter
decrease requires a new interval. A growing durable history consumes disk
space even while the active reservation stays flat.
