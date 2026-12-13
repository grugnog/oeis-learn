# Implementation Plan — Reliable simplification, faster training and better discovery analysis

**Branch** `004-harden-discovery` · **Date** 2026-12-13 · [Spec 004](spec.md) at `ece111d8`

## Summary

Keep the live learner advancing while developing and testing on CPU. Measure at full
comparison coverage first. Fix unsafe rewrites and reduce repeated execution before
tuning the worker split. Requalify from a pinned save, catch up with subsequent work
and require an explicit decision before replacing the running state.

The first independently useful release is a safer simplifier with replayable failures.
Recovery, throughput and listings can ship on their own evidence. Active research stays
in this feature without blocking unrelated releases. Plan for one unattended workstation
validation command and at most one compact upload per release candidate.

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
  of first qualifications. Preserve the existing draw and edit mix and execution limits.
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
