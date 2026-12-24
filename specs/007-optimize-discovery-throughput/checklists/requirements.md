# Specification Quality Checklist: Improve steady-state discovery throughput

**Purpose** Validate that the maintainer can judge scope, evidence, behavior
and adoption before planning the optimization work.

**Created** 2026-12-20

**Feature** [Spec 007](../spec.md)

## Content Quality

- [x] The specification protects existing interfaces and leaves the choice of implementation to the plan.
- [x] The stories address useful discovery work, operator time and informed choices.
- [x] Readers can evaluate the desired outcomes without inspecting the learner.
- [x] All mandatory sections of the resolved template are present.

## Requirement Completeness

- [x] No unresolved clarification markers remain.
- [x] Each functional requirement is unambiguous and testable.
- [x] Success criteria include measurable outcomes.
- [x] The criteria are independent of the implementation technology.
- [x] Every story has an independent test and acceptance scenarios.
- [x] Edge cases cover misleading gains, failed work and incomplete observations.
- [x] Scope and exclusions are explicit.
- [x] Dependencies and assumptions about timing, replay and hardware are stated.

## Feature Readiness

- [x] Every requirement has corresponding acceptance evidence.
- [x] Stories cover prioritization, optimization, solver selection and adoption.
- [x] The outcomes distinguish demonstrated benefit from an inconclusive or negative result.
- [x] The feature leaves design decisions for planning.

## Notes

The first review found three ambiguities affecting testability and acceptance.

- Story 3 grouped a solver that “skips hard inputs” with a solver returning
  invalid answers. The revised scenario counts early exits as unsolved and
  charges their cost. FR-011 disqualifies invalid answers independently.
- “Every retained optimization has a positive net benefit” in SC-003 left
  comparable solvers ambiguous. SC-003 now governs speed claims. SC-004
  covers an approved replacement at equivalent rates and cost.
- “At most three commands” in SC-006 could count an interrupted attempt
  twice. Repeating an unchanged command to resume stays in its original round.

All 16 checks passed on the second review. The solver margins and confidence
rule are a decision before trials under FR-010. This review establishes
readiness for planning. Performance comparisons are pending.

The [round-one assessment](../../006-profile-whole-system/refresh.md)
now supplies the FR-001 evidence. Its worker-count difference and repeated
slow regions prompted the matching checks in Story 1 and FR-014. Story 2,
FR-007, FR-018 and SC-002 now cover concurrent admission routes, capacity
decisions and pauses across solver deadlines. The original throughput,
approval and workstation-round criteria remain in force.

The alignment review covers the [worker replacement](../plan.md#worker-management)
and [fitting decisions](../plan.md#fitting-decisions). Story 2 and FR-003
require evaluation of the full replacement alongside smaller controls.
The plan selects Rust. SC-002 tests the same scheduling and startup
behavior regardless of implementation. Story 3, FR-010–012 and SC-004
separate incoming requests from original solver assignments and keep any
increase in time per hard fit outside the equivalence comparison.

| Requirements | Stories | Acceptance evidence |
| --- | --- | --- |
| FR-001, FR-002, FR-003 | 1, 2 | SC-001 accounts for A through M and changes in priority. SC-003 distinguishes measured gains from estimates. |
| FR-004, FR-005, FR-006, FR-007 | 2, 3, 4 | SC-002 checks replay, [startup sizing](../contracts/trials.md#automatic-sizing), independent qualification, comparison coverage and recovery. SC-004 covers different valid answers. SC-007 verifies [Python compatibility](../contracts/trials.md#python-compatibility) after cleanup. |
| FR-008, FR-009 | 2 | SC-003 checks net cost under contention and operation without optional hardware features. |
| FR-010, FR-011, FR-012 | 3, 4 | SC-004 checks [both fitting populations](../data-model.md#fitting-populations), cost and uncertainty. SC-007 requires [selection evidence](../contracts/solver.md#downstream-decisions) where applicable and the maintainer’s decision. |
| FR-013, FR-014 | 2, 4 | SC-003 and SC-005 restrict each claim to its tested scope and require a gain beyond variation. |
| FR-015, FR-016 | 4 | SC-006 checks the number of rounds, archive size, reuse of completed work and source protection. |
| FR-017, FR-018, FR-019 | 1, 2, 4 | SC-002 and SC-005 check matched sustained rates, unchanged useful work and successful recovery. |
| FR-020 | 4 | SC-007 covers cleanup, approval records and rollback. |
