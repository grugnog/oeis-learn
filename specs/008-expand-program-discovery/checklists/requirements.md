# Specification Quality Checklist: Expand program discovery across the OEIS catalog

**Purpose** Review scope, evidence boundaries and readiness for planning.
**Created** 2026-12-24
**Feature** [Spec 008](../spec.md)

## Content Quality

- [x] The specification leaves languages, storage engines, algorithms and library choices to planning.
- [x] Stories focus on verified discoveries, trustworthy evidence and operator control.
- [x] A researcher or operator can judge the examples without inspecting the implementation.
- [x] All mandatory sections of the resolved feature template are present in order.

## Requirement Completeness

- [x] No unresolved clarification markers remain.
- [x] Requirements identify specific inputs, actions and observable results.
- [x] Success criteria include checkable counts, comparisons and operating rates.
- [x] Outcomes can be verified independently of implementation technology.
- [x] Every story has an independent test and acceptance scenarios.
- [x] Edge cases address missing positions, failure semantics, source changes, interrupted work and duplicate credit.
- [x] Scope excludes unrelated architecture changes, automatic retraining and unapproved policy adoption.
- [x] Dependencies cover historical replay, policy amendment, source authentication and hardware evidence.

## Feature Readiness

- [x] Each functional requirement maps to an acceptance check below.
- [x] The six stories cover ordinary discovery, manual exploration, maintenance and recovery.
- [x] Outcomes distinguish correctness, efficiency, search quality and inconclusive evidence.
- [x] Provisional trials and implementation comparisons live in [scoping notes](../scoping.md).

## Notes

The first pass exposed two misleading measures. “100 distinct program evaluations”
could hide repeated calls, so SC-002 counts actual calls. Measuring backlog
“at the selected operating rate” allowed choosing an arbitrarily slow input.
SC-008 now fixes the incoming trace and requires review of lost capacity.
SC-009 makes recovery, monitoring and cleanup independently observable.

| Requirements | Acceptance evidence |
| --- | --- |
| FR-001–006 | Story 1 and SC-001–003 cover exhaustive agreement, execution sharing, hidden-data isolation, stalled groups and replay. |
| FR-007–011 | Stories 2, 3 and 5 and SC-001, SC-003–004 cover late divergence, eligibility, continuous weighting and historical evidence. |
| FR-012–016 | Stories 3 and 6 and SC-004–005 cover optional maintenance, retry, rollback and full bound comparisons. |
| FR-017–020 | Stories 4 and 5 and SC-006–007 cover search, explanations, independent transfer tests, diversity and attribution. |
| FR-021–022 | Stories 1, 3 and 5 and SC-008–009 cover pressure, recovery, profiling, trade-offs and retirement. |

Checked items indicate specification quality only. The maintainer still reviews
the proposed constitutional amendment, historical activation and policy choices
before adoption. The overnight export informs planning and trial values.
