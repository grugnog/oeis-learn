# Specification Quality Checklist: Simplify and requalify OEIS discoveries

**Purpose**: Review the feature requirements before implementation planning.

**Created**: 2026-12-07

**Feature**: [Simplify and requalify OEIS discoveries](../spec.md)

## Content Quality

- [x] Describes observable qualification, rewrite, recovery and trial behavior. Storage layout, fingerprint width and worker allocation remain planning choices.
- [x] Each story explains the researcher's or operator's need and has an independent test.
- [x] The specification includes all required sections and defines the evidence terms used in the reports.

## Requirement Completeness

- [x] No open clarification markers or template examples remain.
- [x] Qualification has explicit band boundaries, cap, stopping reasons, held-out eligibility, source identity and replay requirements.
- [x] Differential testing defines the 10,001-input target, domain limits, missed catalog predictions, binding scope and treatment of resource improvements.
- [x] Archive migration accounts for every input, distinct bindings, comparison reuse, original fallback, interrupted runs and provenance.
- [x] The random proposal experiment defines its control, comparison budgets, collision behavior, bounded redraws, fallback and outcome measures.
- [x] Completed-test reuse covers both passes and deterministic failures. Restart, transient errors, collisions, changed inputs, repeated training and lookup cost at ten times the history size have acceptance checks.
- [x] The threshold diagnostic reports visible plateaus without changing eligibility. Shared resource exhaustion has an explicit fallback.
- [x] Cleanup preserves historical replay and leaves one admission policy for live and rebuilt discoveries.
- [x] Scope, dependencies, assumptions and edge cases are stated. Success criteria use measurable program behavior.

## Feature Readiness

- [x] Each functional area maps to a user story and measurable acceptance scenarios.
- [x] The two pinned sequence examples distinguish match count from execution count at the first mismatch.
- [x] Partial programs have a visible-only correction path. Held-out failures stay outside automated search decisions.
- [x] Historical reclassification and future admission follow the draft constitution’s evidence policy.

## Notes

The requirements review checked failure and replay boundaries, the meaning of source exhaustion, and the distinction between sharing a qualification and sharing an equivalence comparison. These checks evaluate the specification. Implementation and the archive rebuild are subsequent work.
