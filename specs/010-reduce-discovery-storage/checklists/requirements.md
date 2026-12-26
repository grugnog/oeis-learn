# Specification quality checklist — Reduce discovery storage

**Created** 2026-12-25 · [Feature](../spec.md) · [Plan](../plan.md)

**Purpose** Check completeness and testability before planning.
This review covers design readiness. Implementation tests and performance
measurements remain open in the [task list](../tasks.md).

## Content quality

- [x] The specification describes operator and researcher outcomes.
- [x] Storage technologies, interfaces and implementation choices live in the design.
- [x] Each story explains its user value in ordinary language.
- [x] All mandatory sections are present.

## Requirement completeness

- [x] No unresolved clarification markers remain.
- [x] Each requirement has an observable acceptance test.
- [x] Measurable outcomes include storage, time, capacity and recovery.
- [x] Success criteria do not prescribe implementation technology.
- [x] Acceptance scenarios cover preflight, migration, training, recovery and performance decisions.
- [x] Edge cases include incomplete coverage, changed inputs and damage.
- [x] Scope preserves existing science, history and restart behavior.
- [x] Assumptions and external dependencies are identified.

## Feature readiness

- [x] Each requirement has a testable outcome in the specification.
- [x] Primary workflows have independent tests and a fallback.
- [x] The specification defines how to judge each proposed target.
- [x] Operational and technical choices are separated from user requirements.

## Review notes

The initial review found three gaps. The second review passed all 16
checklist items after these revisions.

- US1 previously ended at “per hour and per save”. It could declare
  success just before the next save ran out of space. FR-012 and SC-001
  now cover the next save and the period of continued training.
- US2's “repeat on a changed catalog” left storage-only conversion
  ambiguous. FR-013 and SC-004 separate these operations and test
  repeated conversion with unfinished and unsuccessful work.
- SC-005 covered “equal training work through drain and save” without
  testing sustained learning or the cost of retrieving individual records.
  US5 and SC-007–009 cover steady rates, mature reads, invalid comparisons
  and inconclusive runs. US4 makes fallback mandatory even when the
  optional backup optimization is declined.

## Verification matrix

| Requirements | Primary evidence | Tasks | Outcomes |
| --- | --- | --- | --- |
| FR-001, FR-002 | Device reconciliation, held-out peaks and forced pressure | T008–T014 | SC-001 |
| FR-003, FR-004 | Complete canonical export, reassessment, ordering, old seals and direct comparison | T004–T005, T023, T026–T036, T041–T043 | SC-002, SC-004 |
| FR-005 | Resume, changed pins, v1 isolation, activation, repack and rollback | T024–T025, T037–T043, T060, T068 | SC-001, SC-002, SC-004 |
| FR-006 | Empty, unresolved, changed inputs, cache eviction and cold replay | T044, T049–T050 | SC-003, SC-004 |
| FR-007, FR-008 | Delivery, support, edits, scoring, credit, review and repair | T045–T048, T051–T058 | SC-003, SC-004 |
| FR-009 | Damage, independent recovery, pins and reclamation | T059–T066 | SC-004, SC-006 |
| FR-010 | Matched baseline, performance gates and combined release | T001–T007, T015–T022, T043, T058, T061, T066–T069 | SC-001–SC-009 |
| FR-011 | Binary equality, binding identity and bounded reads | T023, T028–T034, T047, T052–T055 | SC-002–SC-005, SC-008 |
| FR-012 | Next save, available time and unknown growth | T009, T012–T014, T068 | SC-001 |
| FR-013 | Conversion repeated without policy change versus reassessment | T025, T039–T043, T060 | SC-004 |
| FR-014, FR-015 | Matched work, sustained rates and operator decisions on unresolved thresholds | T015–T022, T043, T058, T066–T068 | SC-001–SC-009 |
