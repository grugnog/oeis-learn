# Implementation Plan — Reliable simplification, faster training and better discovery analysis

**Branch** `004-harden-discovery` · **Original plan** 2026-12-14 at `ece111d8` · [Spec 004](spec.md)

## Summary

Keep the live learner advancing while developing and testing on CPU. Measure at full
comparison coverage first. Fix unsafe rewrites and reduce repeated execution before
tuning the worker split. Requalify from a pinned save, catch up with subsequent work
and require an explicit decision before replacing the running state.

The first independently useful release is a safer simplifier with replayable failures.
Recovery, throughput and listings can ship on their own evidence. Active research stays
in this feature without blocking unrelated releases. Plan for one unattended workstation
validation command and at most one compact upload per release candidate.

## Post-G84 implementation

Direct recovery missed the routine target. Preserve ordered winners and counters in
each new checkpoint and bind them to a digest of the compact tables. Verify the
current contents on restart. Keep direct and exhaustive activation available.
Compress large parent graphs in the weights-only envelope and preserve shared
candidate identity. Use separate v2 test storage, leaving sealed and rollback
files intact. The [short rehearsal](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#short-post-g84-rehearsal) measures
a single normal training window and a private save and restart with the new rules
and fuel budget. Run requalification regressions, fault injection and encoder
analysis locally.

The [maintenance plan](#maintenance-of-the-current-run) follows that rehearsal.
Its conversion starts from a stopped source. It supersedes the earlier requirement
to keep historical readers and experimental workflows installed after migration.

## Technical Context

- **Language and dependencies** Python 3.12+, PyTorch 2.15+, Z3 5.4.1.0, Rust 2021 on stable,
  PyO3 0.30 via maturin, Wasmtime 51 and the existing arbitrary-precision WASM guest.
- **Storage** Clean format 6, SQLite, generation bundles, conversion and earlier histories
  and the pinned local catalog. A compact model supports scoring only.
- **Testing** Cargo workspace, pytest, installed wheel, historical CPU replay, disposable
  continuation and integrated HIP checks.
- **Target and type** Existing Linux command-line trainer and native extension. Use CPU
  for development and the Ryzen AI Max+ 395 with rootless Podman and HIP for validation.
- **Scale** G52 includes 12,128,610 audits. Work must be bounded in memory. Measure
  additional allocated bytes above the intact installation, including rollback.
- **Performance goals** Test a 1,000-original exploratory round in at most ten minutes
  and routine recovery in under 300 seconds. Compare useful work per second independently
  of first qualifications. Preserve the existing draw and edit mix and all archived execution limits.
- **Decisions** [Phase 0](research.md) selects full checking, exact native reuse,
  journaled reconciliation and measured improvements to the current recovery path.
  Only introduce an additional training view if direct reads fall short. Keep DuckDB
  and Parquet confined to an offline comparison.

## Constitution Check

[Draft 3.0.0-draft.1](../../.specify/memory/constitution.md) governs this review.
The proposed scope passes the initial check. No change to the learner, search policy,
evidence thresholds or recovery guarantees is needed to begin research.

| Gate | Before research |
| --- | --- |
| I and search review | Preserve typed generation, independent draws, encoder inputs and fitted structures. Keep experiments separate from search. |
| II | Preserve signed original indices and the visible split. Independently qualify the frozen executable at every rate. |
| III | Retain verified coverage, held-out support, weighting and visible-only corrections. |
| IV | Keep frequent execution in Rust and live updates in the existing trainer. |
| V | Retain bounded jobs, one-action recovery, a durable predecessor and exactly-once credit. |
| Simplified evidence | Keep originals and bindings. Compare 100% of changed pairs by default. Trust requires separate approval. |
| Governance | Retain historical policies, prior guests, membership and checkpoint replay. No automatic ratification. |

## Project Structure

### Documentation (this feature)

```text
specs/004-harden-discovery/
├── spec.md
├── checklists/requirements.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/
│   ├── operator.md
│   └── measurements.md
└── quickstart.md
```

### Source Code (repository root)

```text
crates/oeis-core/src/
    simplify/  grammar.rs  lowering.rs  binding.rs  runtime.rs
    comparison.rs  score.rs  catalog.rs  matching.rs  tested_cache.rs
src/oeis_learn/
    cli.py  run.py  attribution.py  handoffs.py  timing.py  workers.py
    rewrite.py  qualification.py  tested.py  state.py  compact.py
    rebuild.py  rebuild_inventory.py  clean_state.py  archive_reader.py  novelty.py
    listing.py  catalog_build.py  learning.py  encoder.py  writer.py
assessment/collector.py
scripts/
    discovery-study.py                    proposed offline entry point
    validate-requalification-hip.sh  validate_requalification_hip.py
    clean-state-canary.py  run-hip.sh  hip-history.sh  monitor-progress.py
    benchmark-clean-state.py  profile-hip.py  stall_capture.py  trace-hip.sh
crates/oeis-core/tests/  tests/
```

**Structure decision.** Keep typed program operations, exact integer work and hot execution
in the existing Rust crate. Python owns scheduling, publication, reporting and offline
studies. Add small study functions under `assessment/` behind one driver. Reuse current
argument parsing, handoff receipts and fixtures. Keep application state independent of
the study directory. No new service, queue, general experiment runner or default storage
migration is required.

## Phase 1 design

Start with the [evidence inventory](research.md#evidence-available-before-implementation)
and [measurement contract](contracts/measurements.md). The
[data model](data-model.md) defines what may be reused and what must survive.
The [operator contract](contracts/operator.md) defines proposed CLI changes and
the [quickstart](quickstart.md) separates current checks from acceptance runs.

### Delivery order and release gates

| Work in dependency order | Requirements | Studies | Release evidence |
| --- | --- | --- | --- |
| Pin inputs, reconcile counters and characterize stalls | FR-001–006, FR-028 | 9 | SC-008, plus the inventory in SC-013 |
| Verify each rule and correct unsafe behavior at full coverage | FR-007–011 | 1–2 | SC-001–002 and mandatory checks in SC-003 |
| Reuse exact work and build a resumable compact destination | FR-015–018 | 3 | SC-004–005, SC-007 |
| Measure remaining comparison cost and possible misses offline | FR-012–014 | 4 | SC-003, separate maintainer decision for any exception |
| Improve verified save, recovery and retention | FR-019–021 | 5–6 | SC-006–007, historical replay |
| Share recipient work, then compare worker settings | FR-022–023 | 7–8 | SC-008–009 |
| Add read-only filters, ranking and supporting evidence | FR-024–026 | 10, 12 | SC-010, decoding and selection in SC-011 |
| Measure reliance and adaptation on CPU | FR-027 | 9, 11 | SC-011, independent evidence for any predictive claim |
| Rehearse the release and reconcile any moving source | FR-028–030 | All applicable | SC-012–014 |

Only local dependencies impose ordering. Recovery instrumentation and reporting can
start as soon as the baseline is pinned. Worker comparisons follow removal of proven
duplicate costs. Rate trials follow optimization of full checking. Record a disposition
for each of the twelve questions, including conditional trials that never trigger.
An open study limits the corresponding claim. For example, recovery can ship while
adaptation awaits a second checkpoint.

### Measure before changing behavior

Keep the visible split, fitting positions, edit mix, raw independent draw and example
weights fixed. Attach first-qualification counts to existing admission and generation
records. Preserve inherited history and the original 100-match reports through conversion.
Use the G34–52 window as a denominator test and a restart fixture to distinguish
first solves, promotions and retries. Perturb hidden values to prove that generation,
fitting, visible ranking and editing choices remain unchanged.

Extend existing timings and monitoring with monotonic stage intervals and useful
training boundaries. Persist endpoints at publication. Keep operating system, device
and thread snapshots for stalled intervals. Report unexplained pauses when those
observations cannot assign a cause. Keep high-volume traces off by default.

### Fix and price the simplifier

Use the same Rust normalization and Python `rewrite.review` for live work and replay.
Record each family's guards, possible removed or reordered evaluations and permitted
bindings alongside its tests. Verify grammar acceptance, token target, slot sharing,
assignment remapping and a second normalization. Exercise eager and lazy control flow,
zero-trip and nested loops, failing conversions, overflow, asymmetric costs and
compaction near resource boundaries. Preserve minimized cases and their source keys.

Start with the historical losses. Fix or disable unsafe transformations before timing
new ones. Test backward liveness through loop entry and back edges to a fixed point.
A dead target alone cannot justify suppressing a failing evaluation. Preserve bound
evaluation, counter initialization and observable exit values. Intersect proofs of
unchanged typed defaults at joins and invalidate them on possible writes. Compare
empty constructs and literal control-to-integer folds as separate switchable changes.
Use successive baselines and the held-back stopping test in study 2.

#### Phase 12 — Structural improvement on CPU

Use the [exploration](simplifier-exploration.md) to choose regression tests
and candidate order. Its proxy estimates authorize no switches. Leave the
Phase 11 validation candidate and T093 independent. Reuse returned evidence
and disposable CPU copies. Consolidate any genuine missing data into one
request only after checking existing files. Keep the large panels outside Git.

1. Extend the existing round scorer and rule registry. First test paired draws,
   authenticated windows, versioned cache separation and original fallback.
   Use the same native lowering, writer round trip and Python review for both
   admission paths. Preserve old versions for replay. A refit invalidates
   binding-derived facts. Never infer totality or range from sampled executions.
2. Start with loop liveness, evaluated bounds and empty control flow. Then test
   typed defaults, small control folds and proved intervals. Isolate literal
   materialization and its fuel cost. Next test direct cancellation and factoring,
   then bounded matching across sums. Revisit copies, redundant stores and
   adjacent single-use definitions only if earlier families leave a measurable
   opportunity. Keep Binaryen and egg in the isolated experiment. Preserve the
   current executable validator and the grammar for fitted templates.
3. For each candidate, test the rule alone, the last accepted set plus that
   rule and the relevant interactions, including removal from the combination.
   Review recurrence, branches, shared work and slots by hand. Charge the actual
   target including declarations, references and EOS. Reject a lost example,
   an unaccounted comparison or a speed-only change. Apply the
   [measurement contract](contracts/measurements.md#studies-14--safety-cost-and-comparison-coverage)
   before changing a baseline. Record decisions and the structural stopping count.
   Require an independent release decision before any production enablement.

Use `Catalog` to obtain the original ordered indices. For documented infinite domains
only, supplement after published positions to 10,001 distinct inputs. Compare under
identical resources past shared errors. Independently qualify the selected executable
through its first failure, verified end or cap. Keep the two cursors independent even
when sharing outputs. Test a catalog failure at index 123 and comparison loss at 500.

Start with bounded worker-local reuse around `Prepared.execute`. Prepare each side
once per batch, retain exact integer and deterministic error results, and use a fresh
store and limits per miss. Verify full keys in both native and persistent caches.
Have `tested.py` retain exact dual exhaustion only for fallback and keep transient
interruptions retryable. Use [the decision order](data-model.md#decision-order) in
both admission paths. Measure hit validation as well as misses.

Run reduced coverage only on copies. Production retains 100% including all mandatory
classes. A later exception requires a recorded rate, version, trust evidence, measured
cost and detection risk. On contrary evidence reinstate full comparison, disable the
rule, find exposed attempts including unchecked selections, withhold their examples
and donors, and requalify originals. Widen the affected set whenever trace or guard
scope is uncertain. Retain prior checkpoints and learning history.

### Rebuild without losing new work

1. Use a consistent SQLite read transaction and WAL-aware backup for the bulk pin.
   Open and retain the matching bundle before rotation, verify its digest and summary,
   and retry selection on a race. Release the live read transaction promptly.
   Retain verified access to immutable dependencies. Copy or pin just the required
   records of mutable external histories. Resolve remounted roots by record identity.
   For A000982 require its G3 reference even when later visits reproduce the selection.
2. Extend `rebuild_inventory.py` and `rebuild.py` to enumerate originals across
   conversions. Keep an exhaustive mode as the oracle. Re-normalize original structures
   in bounded batches unless non-applicability is proven. Recheck binding guards.
   Pass only exact misses to evaluation. Use worker results in stable source order
   with one journal writer. Atomically record outcomes and progress.
3. Stream into compact tables with `compact.intern`. Share program and result payloads
   while keeping distinct origin links. Group winners after qualification. Preserve
   attempts, resolve retries and recompute both old and new groups when selection
   changes. Seal with `clean_state.seal` only after reconciling active events, counts,
   provenance and zero unresolved inputs. Keep old readers through the conversion.
4. Exercise ordinary resume, explicit catch-up and a second conversion of the output.
   Check the [continuation invariant](data-model.md#requalification-and-continuation)
   against an exhaustive G3 oracle. Include an intervening stronger binding and repair
   of earlier evidence. Restore the last bundle directly. Do not run workers, reconstruct
   pending draws or drop novelty state during publication.
5. Measure growth, transient files and actual extra space with the intact source still
   present. If service cannot overtake new work, or budget or ancestry is uncertain,
   leave the source running. Require the final locked reconciliation and disposable
   continuation in the [cutover contract](contracts/operator.md#live-cutover-is-a-separate-decision)
   before any switch.

### Shorten verified recovery and control growth

Instrument `Archive.publish`, `commit_generation`, `read_bundle`, `select` and
`activate_compact` first. Avoid serializing identical values twice. Resolve interned
objects once per consistent read and time membership joins and decoding separately.
Validate each candidate inside its own recovery attempt, including learner, search,
novelty and training activation. Defer destructive cleanup in `Archive.activate` and
`Novelty.attach` until a complete candidate has passed. A broken head must allow an
independent attempt with its predecessor. Discard partial in-memory restoration and
report the failed component.

Only if measured startup still misses the goal, trial the sealed ordered training
view in [publication and recovery](data-model.md#publication-and-recovery). Anchor it
in both normal and converted bundles. Verify the bytes consumed now and authenticate
deferred dependencies before first use. Compare actual next training draws and donor
choices against exhaustive recovery. Exercise unchanged-date corruption, stale seals,
missing history, interrupted writes and full volumes. Measure save costs and deferred
work as well as launch. Keep the simpler path if the additional representation fails
to improve the complete workload.

Start storage trials with the writable tested cache. Retain every required replay
asset and all files covered by historical seals. Test lossless compaction, eviction
and analytical exports on separate copies. Require replay and rollback after eviction.
Charge export, migration and concurrent access to the relevant study.

### Preserve scheduling while reducing duplicate execution

Capture the input to `Run.accept_hits`, including ordered recipients, pending keys
and reserved slots. Keep fan-out four and outstanding cap eight, admission priority
and the fairness opportunity in `Workers.next_stage` after eight ordinary assignments.
Share indexed outputs within a worker. Stop a recipient only on its own evidence.
Use `Handoffs` timestamps for queue, assignment, completion and handler delays. Test
slow jobs, worker loss and restart. If reuse is rare, measure grouping already eligible
recipients within current dispatch limits before considering any wider change. Price
the two fixed splits with identical queues. Retain that experiment. For the follow-up,
use measured worker handoffs only during startup. Grow one pool at a
time through the normal process launcher, then disable startup measurement. Exercise
the settled pool on CPU before a matched check in the next combined HIP run.

### Join reports and evaluate the writer independently

Add an enrichment branch to `listing.py` over the selected publication. Retrieve
revision-matched keyword records and authenticated terms via the pinned catalog.
Follow [filter and tie semantics](contracts/operator.md#enrich-either-listing).
Compute costs per distinct binding and magnitudes per verified window. Stream groups
or use a bounded top-N after grouping. Test both output shapes against an independent
join and preserve the existing state-only path. Keep ranking separate from prediction.

Run masking in the CPU assessment code around `Encoder.forward`. Isolate
`Learner.prepared` and memory caches for each prompt and mask. Use `Writer.sample`,
the normal fitter and independent qualification. Pair model-only trials on fixed
panels. An incomplete training history means unknown exposure. Require independently
unseen families for generalization and untouched suffixes for prediction.

### Validation and workstation boundary

Run focused CPU tests during development and the full CPU workflow, including the
installed wheel, before handoff. Reuse the current handoff test shim. Interrupt a
stage, resume with the same invocation and invalidate only affected receipts after
repair. Exercise the launcher, history mounts, replay, listing, monitoring, profiling
and tracing interfaces. Use a generation-independent continuation check in place of
fixed G105 assertions for candidate validation. Record the last compatible revision.

Combine workstation-only checks in [one candidate invocation](contracts/operator.md#workstation-validation).
Record command and upload counts and keep full diagnostics local. Defer device timing
to a quiet interval. Withhold deployment on missing dependencies, failed acceptance,
a later publication, uncertain lineage or an expired budget. The validation package
never authorizes a live change.

## Maintenance of the current run

See [FR-031–036](spec.md#maintenance-after-the-rehearsal) and the
[local pilot](research.md#does-simplification-erase-random-work). Continue CPU
work while T213 awaits the HIP result. Keep all rehearsal evidence until reviewed.

### Measure wasted proposals locally

Exercise the native generators at production budgets. Use both ordinary visible
parents and the selected G52 panel, separating expression edits, loop edits,
refits and transfers. Use the [measurement definitions](contracts/measurements.md#loss-of-random-variation).
Given the independent-draw result, compare unchanged generation with bounded
replacement offline on the same visible prompts. Include fitting, execution,
verification and redraw cost. Avoid permanent counters in the training loop.
If a missing parent distribution could change the decision, obtain a bounded
sample from an already necessary operation. Label any remaining sampling bias.

### Convert and retrain once

1. Verify the final clean save, catalog, histories and available space. Drive
   the input from `Archive.representatives` in admission order, resolving each
   winning audit and checking the training view against authoritative membership.
   A historical representative flag can refer to an earlier binding. Keep lineage
   out of the evaluation queue. Preserve required evidence once, with integrity
   checks, in the destination or retained history independent of retired roots.
2. Extend the existing rebuild machinery. Group reads by entry, authenticate
   terms once per exact source and window, batch native work, bound in-flight
   bytes and apply backpressure. Share exact deterministic evaluations under
   FR-016. Compare every changed pair over the full required domain and apply
   fallback and independent qualification. Stream compact results to one SQLite
   writer in stable order. Commit each batch with its cursor. Avoid cloning the
   source, a second expanded journal or a second full-size staging database.
3. Measure a stratified slice including long loops, expensive failures and merges.
   Compare a few worker counts and batch sizes against a serial reference. Observe
   read, normalization, execution, verification, write and commit time, CPU/RSS,
   queue stalls, bytes read/written, WAL and temporary peaks. Extrapolate by
   stratum from the actual pin. For a one-day target use
   `inputs / (86,400 − seconds reserved for other stages)` when time remains.
   Show uncertainty, peak extra and total disk including rollback, models and
   retained history. Reuse completed compatible work from the pilot.
4. Seal with `clean_state`. Rebuild the ordered training view, eligible donors
   and witnesses. Validate pending jobs and visible parents, restart only affected
   admissions from their original fits and preserve the search cursor, randomness
   and prior credit. Compare logical outputs with serial results on frozen fixtures.
5. Use `Learner.update` with the existing optimizer, ordinary weighted sampler
   and learning RNG. Initially budget one draw per eligible representative in
   aggregate, rounded up to a complete optimizer batch. Sampling can revisit
   targets. Record actual coverage. Allow the budget to be set before starting.
   Freeze discovery, keep queued work distinct, save periodically and resume
   from the last durable update. Refresh model-dependent caches and prevent
   mixed-version decoding. Compare fixed-panel scores and throughput before and
   after. Reopen and exercise normal discovery on a disposable copy.

### Retire installations and duplicate code

Inventory the known HIP run, conversion and test roots. Protect every available
published model before reclaiming anything that could contain its only copy.
Extract missing companions from verified bundles where possible. Deduplicate
identical payloads while retaining publication identities. Use the existing
compact weights and scoring code. Confirm independent loading and scoring with
the old roots absent. Protect future exports before rotating the last full copy.

After T213, reclaim verified disposable rehearsal copies first if space is needed.
Apply the [operator checks](contracts/operator.md#stopped-maintenance) before
retiring the source. Keep a single supported launch, save and recovery path.
Retain integrity checks and predecessor recovery within it. Use Git for old
readers, conversion tools and completed experiments. Remove redundant entry points,
switches, diagnostics and fixtures after checking consumers and preserving critical
regressions. Verify the installed package, documented commands and container.

## Constitution Check after design

| Gate | Result and verification |
| --- | --- |
| I and search review | Pass. Typed generation, independent sampling, search mix and live model inputs remain fixed. Masking and ranking are offline. |
| II | Pass. Hidden-term perturbation, signed-index replay, separate comparison and independent qualification test the evidence boundary. |
| III | Pass. Only authenticated eligible winners train or donate. Draw-order, stateful-pool and visible-correction tests preserve weighting. |
| IV | Pass. Bounded native reuse and batched handoffs retain one live learner and consistent model versions. |
| V | Pass. Durable predecessor, isolated recovery attempts, restart and moving-source tests cover exactly-once credit and one-action recovery. |
| Simplified evidence | Pass. Binding guards are rechecked. Default full comparison, explicit fallbacks, offline rate trials and withdrawal preserve the amended policy. |
| Governance | Pass. No waiver, live exception, ratification or change to historical contracts. |
| Maintenance | Pass by design. I–II keep proposal tests offline and require full comparisons at matched limits. III–IV retain weighted eligible draws on one learner with bounded native work. V preserves the source until verified selection and a durable predecessor thereafter. Historical evidence stays replayable. |

These are design checks. The [release criteria](spec.md#independent-releases) require
measured results from implementation. No complexity exception is needed.
