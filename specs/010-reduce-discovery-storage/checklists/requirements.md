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
- [x] Acceptance scenarios cover preflight, migration, training, recovery, performance decisions and variety reporting.
- [x] Edge cases include incomplete coverage, changed inputs and damage.
- [x] Scope preserves existing science, history and restart behavior.
- [x] Assumptions and external dependencies are identified.

## Feature readiness

- [x] Each requirement has a testable outcome in the specification.
- [x] Primary workflows have independent tests and a fallback.
- [x] The specification defines how to judge each proposed target.
- [x] Operational and technical choices are separated from user requirements.

## Review notes

**Phase 12 design review, 2026-12-27.** The
[retention policy](../contracts/retention.md) protects the historical
minimum and every qualification. New diagnostic examples are optional.
SC-012 tests failure receipts and sampling separately from the storage
gates. Earlier tests of byte-for-byte failed delivery still apply
to existing receipts. No production policy has changed.

**Direct migration review, 2026-12-27.** The original format-6 publication
determines historical fidelity and storage. Check current decisions
and training under the target rules separately. The [comparison](../contracts/measurement.md#format-6-comparison)
bounds the allowance for new evidence and charges every byte at peak.
The [layout decision](../plan.md#layout-decision) and optional aggregate
queries have separate outcomes. [Phase 11](../tasks.md#phase-11--direct-format-6-migration)
remains open. No full-size test, timing campaign or migration is authorized.

**Retention review, 2026-12-26.** All 16 checks pass for the revised scope.
The earlier assumption of unchanged reporting conflicted with estimating
variety. US6 and FR-016–017 isolate that change from the existing exact
measures. SC-010 proposes measurable error and space limits. US3 and US4
now exercise failed redelivery, independent copies and safe cleanup.
FR-018–019 and SC-011 keep scientific history and all retained saves
replayable. This review confers no runtime or performance approval.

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
| FR-001, FR-002 | Device reconciliation, stratified sampling, held-out peaks and forced pressure | T008–T014, T079–T080, T120–T122, T128, T209, T211, T213–T214 | SC-001 |
| FR-003, FR-004 | Complete canonical export, reassessment, ordering, old seals and direct comparison | T004–T005, T023, T026–T036, T041–T043, T120–T124, T127, T211, T213–T214 | SC-002, SC-004 |
| FR-005 | Direct import, resume, changed pins, v1 isolation, activation and rollback | T024–T025, T037–T043, T060, T070, T073, T082, T088, T125, T127, T129, T213–T214 | SC-001, SC-002, SC-004 |
| FR-006 | Empty, unresolved, changed inputs, cache eviction and cold replay | T044, T049–T050 | SC-003, SC-004 |
| FR-007, FR-008 | Delivery, support, edits, scoring, credit, review and repair | T045–T048, T051–T058 | SC-003, SC-004 |
| FR-009 | Damage, independent recovery, pins and reclamation | T059–T066, T080, T125, T213 | SC-004, SC-006, SC-011 |
| FR-010 | Matched baseline, performance gates and combined release | T001–T007, T015–T022, T043, T058, T061, T066, T076–T078, T081–T083, T122, T126–T129, T208, T210, T214–T215 | SC-001–SC-011 |
| FR-011 | Binary equality, binding identity and bounded reads | T023, T028–T034, T047, T052–T055, T121, T123–T124, T127, T210, T212 | SC-002–SC-005, SC-008 |
| FR-012 | Next save, available time and unknown growth | T009, T012–T014, T080, T082, T128, T209 | SC-001 |
| FR-013 | Same-policy compaction and separate reassessment after migration | T025, T039–T043, T060, T070, T073–T074, T088 | SC-004 |
| FR-014, FR-015 | Matched work, sustained rates and operator decisions on unresolved thresholds | T015–T022, T043, T058, T066, T078, T081–T082, T128–T129, T208, T210, T215 | SC-001–SC-011 |
| FR-016 | Bounded estimates, explicit labels and exact fitted structure counts | T067–T069, T071–T072, T074–T078 | SC-003–SC-005, SC-007, SC-010 |
| FR-017 | Verified transition, previous period, no implicit precision change | T067, T070–T074, T076–T078, T083 | SC-004, SC-009, SC-010 |
| FR-018 | Required failure payloads, cold evidence, portable history and independent copies | T036, T041, T046, T051–T056, T059–T066, T080, T125, T152, T159–T165 | SC-004–SC-006, SC-008, SC-011 |
| FR-019 | Owner-safe retirement, cache loss, replay cost and repeated cleanup | T044–T046, T050–T051, T057–T060, T065–T066, T080, T125, T162–T165, T170 | SC-001, SC-004, SC-007–008, SC-011–012 |
| FR-020 | Receipt versions, late retries, exact totals and conflicts | T166, T168–T169, T172–T174 | SC-003–004, SC-011–012 |
| FR-021 | Disabled, expired, missing or over-budget samples and unaffected monitoring | T167–T168, T170–T175 | SC-001, SC-004, SC-012 |
| FR-022 | Direct historical support, archive placement, physical copies and parity | T152–T165, T173–T175, T211–T214 | SC-001–002, SC-004–006, SC-008, SC-011 |
